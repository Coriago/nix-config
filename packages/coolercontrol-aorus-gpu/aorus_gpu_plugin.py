"""CoolerControl device service plugin for the GIGABYTE AORUS RTX 30 LCD Edge View and RGB.

Both controllers sit on the GPU's "NVIDIA i2c adapter 1": the LCD at 0x61 (LCD firmware F2.x)
and the RGB controller at 0x60. The RGB controller is only ever written: reading it reportedly
wedges the GPU's I2C engine until a full power cycle.

Protocols: whiwoon/aorus-rtx30-lcd (LCD) and SignalRGB's Gigabyte_Gen3_GPU plugin (RGB).
"""
import argparse
import ctypes
import fcntl
import glob
import hashlib
import io
import json
import logging
import os
import signal
import struct
import threading
import time
from concurrent import futures

import grpc
from PIL import Image

from coolercontrol.device_service.v1 import (
    device_service_pb2_grpc,
    health_pb2,
    initialize_device_pb2,
    lcd_pb2,
    lighting_pb2,
    list_devices_pb2,
    reset_channel_pb2,
    shutdown_pb2,
    status_pb2,
)
from coolercontrol.models.v1 import (
    channel_info_pb2,
    device_info_pb2,
    device_pb2,
    driver_info_pb2,
    lcd_info_pb2,
    lighting_modes_pb2,
)

VERSION = "0.1.0"
log = logging.getLogger("aorus-gpu")

# (vendor, device, subsystem vendor, subsystem device) -> model
SUPPORTED = {
    (0x10DE, 0x2208, 0x1458, 0x4081): "GIGABYTE AORUS GeForce RTX 3080 Ti MASTER",
}

# ---------------------------------------------------------------- I2C

LCD_ADDR, RGB_ADDR = 0x61, 0x60
I2C_RDWR, I2C_M_RD = 0x0707, 0x0001


class _Msg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint16), ("flags", ctypes.c_uint16),
                ("len", ctypes.c_uint16), ("buf", ctypes.POINTER(ctypes.c_uint8))]


class _RdwrData(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(_Msg)), ("nmsgs", ctypes.c_uint32)]


def find_gpu():
    """(i2c dev path, pci address, model) of a supported card, or None."""
    for name_file in glob.glob("/sys/class/i2c-dev/i2c-*/name"):
        with open(name_file) as f:
            if not f.read().startswith("NVIDIA i2c adapter 1 at "):
                continue
        adapter = os.path.realpath(os.path.dirname(name_file) + "/device")
        pci = os.path.dirname(adapter)

        def read_id(attr):
            with open(f"{pci}/{attr}") as f:
                return int(f.read(), 16)

        ids = tuple(read_id(a) for a in ("vendor", "device", "subsystem_vendor", "subsystem_device"))
        if ids in SUPPORTED:
            return "/dev/" + os.path.basename(adapter), os.path.basename(pci), SUPPORTED[ids]
        log.info("NVIDIA adapter 1 at %s has unsupported ids %s", pci, " ".join(f"{i:04x}" for i in ids))
    return None


class Bus:
    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR)

    def close(self):
        os.close(self.fd)

    def xfer(self, addr, data, read_len=0):
        if addr not in (LCD_ADDR, RGB_ADDR) or (addr == RGB_ADDR and read_len):
            raise ValueError(f"refusing transfer to 0x{addr:02x} (read {read_len})")
        wbuf = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
        msgs = [_Msg(addr, 0, len(data), wbuf)]
        rbuf = None
        if read_len:
            rbuf = (ctypes.c_uint8 * read_len)()
            msgs.append(_Msg(addr, I2C_M_RD, read_len, rbuf))
        arr = (_Msg * len(msgs))(*msgs)
        fcntl.ioctl(self.fd, I2C_RDWR, _RdwrData(arr, len(msgs)))
        return bytes(rbuf) if rbuf is not None else None


# ---------------------------------------------------------------- LCD protocol

MAGIC = b"\xCB\x55\xAC\x38"
OP_FIRMWARE, OP_STATE = 0xD6, 0xDE
OP_OVERLAY, OP_MODE, OP_POWER = 0xE1, 0xE5, 0xE7
OP_UPLOAD_HEADER, OP_UPLOAD_MARK = 0xF1, 0xF2
# Firmware display modes; E5 takes mode + 1.
MODE_BUILTIN = {"builtin-1": 0, "builtin-animation": 6}
MODE_IMAGE, MODE_GIF = 3, 5
OVERLAY_DEFAULT = ([1] * 8, 4)                  # every widget, 4 s refresh (factory state)
W, H = 320, 170
FRAME_BYTES = W * H * 2
GIF_MAX_BYTES, GIF_MAX_FRAMES = 4 * 1024 * 1024, 255
# flash address, storage type
SLOT_IMAGE, SLOT_GIF = (0x01F25800, 1), (0x00000000, 2)


def lcd_packet(op, *args):
    body = bytes([op]) + MAGIC + bytes(args)
    return body + bytes(256 - len(body))


def rgb565(img):
    raw = img.convert("RGB").resize((W, H)).tobytes()
    px = [(raw[i] >> 3) << 11 | (raw[i + 1] >> 2) << 5 | raw[i + 2] >> 3
          for i in range(0, len(raw), 3)]
    return struct.pack(f"<{len(px)}H", *px)


def rle(px):
    """GCC Compress_RLE: u16 LE token heads; bit 15 = run of one pixel, else literal pixels."""
    n = len(px) // 2
    v = struct.unpack(f"<{n}H", px)
    out = bytearray()
    i = 0
    while i < n:
        end = i + min(0x7FFF, n - i)
        lit, run = end - i, 0
        if end - i >= 4:
            for j in range(i, end - 2):
                if v[j + 1] == v[j] and v[j + 2] == v[j]:
                    k = j + 3
                    while k < end and v[k] == v[j]:
                        k += 1
                    lit, run = j - i, k - j
                    break
        if lit:
            out += lit.to_bytes(2, "little") + px[2 * i:2 * (i + lit)]
        if run:
            s = 2 * (i + lit)
            out += (run | 0x8000).to_bytes(2, "little") + px[s:s + 2]
        i += lit + run
    return bytes(out)


def container(blobs, fmt):
    """u16 count | per frame [u32 inclusive end offset, u16 w, u16 h, u16 fmt] | data (LE)."""
    out = bytearray(len(blobs).to_bytes(2, "little"))
    end = 2 + 10 * len(blobs)
    for b in blobs:
        end += len(b)
        out += struct.pack("<IHHH", end - 1, W, H, fmt)
    return bytes(out) + b"".join(blobs)


def gif_container(img):
    """(container, frame count, delay ms) for an animated image, decimated to fit the slot."""
    frames, delays = [], []
    for k in range(getattr(img, "n_frames", 1)):
        img.seek(k)
        frames.append(rle(rgb565(img)))
        delays.append(img.info.get("duration", 100) or 100)
    step = max(1, -(-len(frames) // GIF_MAX_FRAMES))
    while True:
        picked = frames[::step]
        blob = container(picked, 3)
        if len(blob) <= GIF_MAX_BYTES:
            break
        step += 1
    delay = max(1, min(255, round(sum(delays) / len(delays)) * step))
    return blob, len(picked), delay


class Lcd:
    def __init__(self, bus):
        self.bus = bus

    def query(self, op):
        return self.bus.xfer(LCD_ADDR, lcd_packet(op), 4)

    def cmd(self, op, *args):
        self.bus.xfer(LCD_ADDR, lcd_packet(op, *args))

    def firmware(self):
        r = self.query(OP_FIRMWARE)
        if r[0] != OP_FIRMWARE:
            raise OSError(f"unexpected LCD firmware response {r.hex(' ')}")
        return f"F{r[1] >> 4}.{r[1] & 0xF}"

    def powered(self):
        return self.query(OP_STATE)[2] == 1

    def power_on(self):
        self.cmd(OP_POWER, 1)

    def mode(self, mode):
        self.cmd(OP_MODE, mode + 1)

    def overlay(self, widgets, interval):
        self.cmd(OP_OVERLAY, *widgets, interval)

    def upload(self, slot, blob, frames=0, delay_ms=0):
        addr, storage = slot
        npages = len(blob) // 256 + 1
        data = blob + bytes(npages * 256 - len(blob))
        erase = 2 if len(blob) >= 20480 else 1
        wait = -(-len(blob) // 65536) * 2.0 if erase == 2 else -(-len(blob) // 4096) * 0.4
        header = (bytes([OP_UPLOAD_HEADER]) + MAGIC + addr.to_bytes(4, "big") + bytes([storage])
                  + npages.to_bytes(4, "big") + frames.to_bytes(2, "big")
                  + bytes([delay_ms, erase, 0]))
        log.info("uploading %d bytes (%d pages, %d frames)", len(blob), npages, frames)
        time.sleep(2.0)
        self.cmd(OP_UPLOAD_MARK, 1)
        time.sleep(0.5)
        self.bus.xfer(LCD_ADDR, header + bytes(256 - len(header)))
        time.sleep(wait + 1.0)
        for i in range(npages):
            for attempt in range(9):
                try:
                    self.bus.xfer(LCD_ADDR, data[i * 256:(i + 1) * 256])
                    break
                except OSError:
                    if attempt == 8:
                        raise
                    time.sleep(0.25)
            time.sleep(0.001)
        time.sleep(0.5)
        self.cmd(OP_UPLOAD_MARK, 2)
        time.sleep(0.5)


# ---------------------------------------------------------------- RGB protocol

# zone id, led count, label
ZONES = [(0x02, 3, "left fan"), (0x03, 3, "front fan"), (0x04, 3, "right fan"),
         (0x05, 3, "side"), (0x06, 6, "top")]


def rgb_apply(bus, colors):
    """One (r, g, b) per zone."""
    bus.xfer(RGB_ADDR, bytes([0xD6]) + bytes(31))
    time.sleep(0.05)
    for (zone, count, _), (r, g, b) in zip(ZONES, colors):
        pkt = bytes([0xE6, zone, 0x01, 0x64, 0x02, 0x03, count] + [r, g, b] * count)
        bus.xfer(RGB_ADDR, pkt + bytes(32 - len(pkt)))
        time.sleep(0.02)


# ---------------------------------------------------------------- device worker

class Device:
    """Applies the latest requested LCD and lighting settings on one background thread, so RPCs
    return at once even though an upload takes from 20 s to minutes."""

    def __init__(self, dev_path, pci, model, state_path):
        self.dev_path, self.pci, self.model = dev_path, pci, model
        self.state_path = state_path
        self.cond = threading.Condition()
        self.pending = {}
        self.stopped = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def submit(self, kind, setting):
        with self.cond:
            self.pending[kind] = setting
            self.cond.notify()

    def stop(self):
        with self.cond:
            self.stopped = True
            self.cond.notify()

    def _run(self):
        while True:
            with self.cond:
                while not self.pending and not self.stopped:
                    self.cond.wait()
                if self.stopped:
                    return
                kind = "lighting" if "lighting" in self.pending else next(iter(self.pending))
                setting = self.pending.pop(kind)
            bus = None
            try:
                bus = Bus(self.dev_path)
                if kind == "lighting":
                    rgb_apply(bus, setting)
                else:
                    self._apply_lcd(Lcd(bus), setting)
            except Exception:
                log.exception("applying %s failed", kind)
            finally:
                if bus:
                    bus.close()

    def _load_state(self):
        try:
            with open(self.state_path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_state(self, state):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(state, f)
        os.replace(tmp, self.state_path)

    def _apply_lcd(self, lcd, setting):
        mode, image_path = setting
        log.info("LCD firmware %s, applying mode %s", lcd.firmware(), mode)
        if not lcd.powered():
            lcd.power_on()
            time.sleep(0.5)
        if mode in MODE_BUILTIN:
            lcd.overlay(*OVERLAY_DEFAULT)
            lcd.mode(MODE_BUILTIN[mode])
            return
        if mode != "image" or not image_path:
            raise ValueError(f"unsupported LCD mode {mode!r} (image {image_path!r})")
        with open(image_path, "rb") as f:
            data = f.read()
        digest = hashlib.sha256(data).hexdigest()
        img = Image.open(io.BytesIO(data))
        animated = getattr(img, "n_frames", 1) > 1
        target, slot = (MODE_GIF, SLOT_GIF) if animated else (MODE_IMAGE, SLOT_IMAGE)
        state = self._load_state()
        slot_key = "gif" if animated else "image"
        # Uploads write the panel's flash: only when the image actually changed.
        if state.get(slot_key) != digest:
            if animated:
                blob, frames, delay = gif_container(img)
                lcd.mode(MODE_GIF)                    # GCC selects GIF mode before uploading
                time.sleep(0.5)
                lcd.upload(slot, blob, frames, delay)
            else:
                lcd.upload(slot, container([rgb565(img)], 1))
            state[slot_key] = digest
            self._save_state(state)
            lcd.mode(MODE_BUILTIN["builtin-1"])       # pass through another mode to redraw
            time.sleep(1.0)
        lcd.overlay([0] * 8, OVERLAY_DEFAULT[1])
        lcd.mode(target)


# ---------------------------------------------------------------- gRPC service

DEVICE_ID = "aorus-gpu"
LIGHTING_MODES = [
    ("static", "Static", 1, 1),
    ("zones", "Per Zone (" + ", ".join(z[2] for z in ZONES) + ")", len(ZONES), len(ZONES)),
    ("off", "Off", 0, 0),
]
# CoolerControl only accepts its own mode names (none, liquid, image, temp, carousel) and runs
# temp and carousel itself by re-uploading images, which would wear the panel's flash. "liquid"
# is borrowed for the built-in stats screen; the UI's "None" resets to the factory animation.
LCD_MODES = [
    ("image", "Image / GIF", True),
    ("liquid", "Built-in Screen", False),
]
LCD_MODE_MAP = {"image": "image", "liquid": "builtin-1"}


class Service(device_service_pb2_grpc.DeviceServiceServicer):
    def __init__(self, device, on_shutdown):
        self.device = device
        self.on_shutdown = on_shutdown
        self.started = time.monotonic()

    def Health(self, request, context):
        return health_pb2.HealthResponse(
            name="aorus-gpu", version=VERSION, status=health_pb2.HealthResponse.STATUS_OK,
            uptime_seconds=int(time.monotonic() - self.started))

    def ListDevices(self, request, context):
        if self.device is None:
            return list_devices_pb2.ListDevicesResponse()
        lighting = lighting_modes_pb2.LightingModes(lighting_mode=[
            lighting_modes_pb2.LightingModes.LightingMode(
                name=n, frontend_name=f, min_colors=lo, max_colors=hi)
            for n, f, lo, hi in LIGHTING_MODES])
        lcd = lcd_info_pb2.LcdInfo(
            lcd_modes=[lcd_info_pb2.LcdInfo.LcdModes(name=n, frontend_name=f, image=img)
                       for n, f, img in LCD_MODES],
            screen_width=W, screen_height=H, max_image_size_bytes=GIF_MAX_BYTES)
        info = device_info_pb2.DeviceInfo(
            channels={
                "lcd": channel_info_pb2.ChannelInfo(label="LCD Edge View", lcd_info=lcd),
                "lighting": channel_info_pb2.ChannelInfo(label="RGB", lighting_modes=lighting),
            },
            # The UI labels devices by model; this sits beside CoolerControl's own NVML GPU entry.
            model=self.device.model.replace("GIGABYTE ", "").replace("GeForce ", "") + " LCD & RGB",
            driver_info=driver_info_pb2.DriverInfo(
                name="aorus-gpu", version=VERSION,
                locations=[self.device.dev_path, self.device.pci]))
        return list_devices_pb2.ListDevicesResponse(devices=[device_pb2.Device(
            id=DEVICE_ID, name="AORUS GPU", uid_info=self.device.pci, info=info)])

    def InitializeDevice(self, request, context):
        return initialize_device_pb2.InitializeDeviceResponse()

    def Shutdown(self, request, context):
        self.on_shutdown()
        return shutdown_pb2.ShutdownResponse()

    def Status(self, request, context):
        return status_pb2.StatusResponse()

    def ResetChannel(self, request, context):
        if request.channel_id == "lcd":
            self.device.submit("lcd", ("builtin-animation", None))
        return reset_channel_pb2.ResetChannelResponse()

    def Lighting(self, request, context):
        mode = request.setting.mode
        colors = [(c.r & 0xFF, c.g & 0xFF, c.b & 0xFF) for c in request.setting.colors]
        if mode == "off":
            colors = [(0, 0, 0)] * len(ZONES)
        elif mode == "static" and len(colors) == 1:
            colors = colors * len(ZONES)
        elif not (mode == "zones" and len(colors) == len(ZONES)):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"bad lighting setting {mode!r}")
        self.device.submit("lighting", colors)
        return lighting_pb2.LightingResponse()

    def Lcd(self, request, context):
        s = request.setting
        if s.mode not in LCD_MODE_MAP:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"unknown LCD mode {s.mode!r}")
        self.device.submit("lcd", (LCD_MODE_MAP[s.mode],
                                   s.image_path if s.HasField("image_path") else None))
        return lcd_pb2.LcdResponse()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--socket", required=True)
    p.add_argument("--state", required=True, help="JSON file remembering uploaded images")
    args = p.parse_args()
    logging.basicConfig(level=os.environ.get("CC_LOG", "INFO").upper(),
                        format="%(levelname)s %(name)s: %(message)s")
    if logging.getLogger().level == logging.NOTSET:
        logging.getLogger().setLevel(logging.INFO)

    found = find_gpu()
    device = None
    if found:
        dev_path, pci, model = found
        bus = Bus(dev_path)
        try:
            log.info("%s on %s, LCD firmware %s", model, dev_path, Lcd(bus).firmware())
            device = Device(dev_path, pci, model, args.state)
        except OSError as e:
            log.error("%s on %s: LCD controller not answering (%s); a full power cycle "
                      "clears a wedged bus", model, dev_path, e)
        finally:
            bus.close()
    else:
        log.warning("no supported AORUS GPU found")

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
    stop = threading.Event()
    device_service_pb2_grpc.add_DeviceServiceServicer_to_server(Service(device, stop.set), server)
    if os.path.exists(args.socket):
        os.unlink(args.socket)
    server.add_insecure_port(f"unix:{args.socket}")
    server.start()
    log.info("listening on %s", args.socket)
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    stop.wait()
    if device:
        device.stop()
    server.stop(1).wait()


if __name__ == "__main__":
    main()
