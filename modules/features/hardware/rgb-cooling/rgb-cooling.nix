# RGB, cooling and LCD control: OpenRGB server, liquidctl, and CoolerControl with the AORUS GPU
# plugin (LCD Edge View and RGB).
{self, ...}: {
  flake.modules.nixos.rgb-cooling = {pkgs, ...}: let
    aorusGpu = self.packages.${pkgs.stdenv.hostPlatform.system}.coolercontrol-aorus-gpu;
  in {
    services.hardware.openrgb = {
      enable = true;
      # Master (Hue 2 512-byte packet support) plus an NZXT N9 X870E entry; no
      # plugins, since the packaged ones are built against 1.1.
      package = pkgs.openrgb.overrideAttrs {
        version = "1.1-unstable-2026-12-07";
        src = pkgs.fetchFromCodeberg {
          owner = "OpenRGB";
          repo = "OpenRGB";
          rev = "86938c51c4fded54c4dcb713f0a607dde1411364";
          hash = "sha256-cL5rtQelsBzGSx51wB6LcwDYVEt4JFSpa29/z1XznGs=";
        };
        patches = [
          ./nzxt-n9-x870e.patch
          ./fix-retroid-udev-rule.patch # escaped quotes break the generated udev rules
        ];
      };
    };

    environment.systemPackages = [pkgs.liquidctl];
    services.udev.packages = [pkgs.liquidctl];

    # Plugin LCD modes typed `None` collide with the UI's "None" entry, so applying any of them
    # reset the channel; and the preview is drawn round for non-square screens. The daemon
    # embeds the UI data, so both are rebuilt.
    nixpkgs.overlays = [
      (final: prev: {
        coolercontrol =
          prev.coolercontrol
          // {
            coolercontrol-ui-data = prev.coolercontrol.coolercontrol-ui-data.overrideAttrs (old: {
              patches = (old.patches or []) ++ [./coolercontrol-ui-rectangular-lcd.patch];
            });
            coolercontrold = prev.coolercontrol.coolercontrold.overrideAttrs (old: {
              patches = (old.patches or []) ++ [./coolercontrold-plugin-lcd-modes.patch];
            });
          };
      })
    ];

    programs.coolercontrol = {
      enable = true;
      plugins.enable = true;
    };

    # The plugin runs as cc-plugin-user and drives the GPU's I2C bus.
    hardware.i2c.enable = true;
    users.users.cc-plugin-user.extraGroups = ["i2c"];

    # The daemon discovers plugins by their manifest in its plugin folder, which it also secures
    # and lets the plugin write state into, so the folder is real and only the manifest is copied.
    systemd.services.coolercontrold = {
      preStart = ''
        install -D -m 644 ${aorusGpu}/share/coolercontrol-aorus-gpu/manifest.toml \
          ${aorusGpu.pluginDir}/manifest.toml
      '';
      restartTriggers = [aorusGpu];
    };
  };
}
