# Tools for managing connected iphones to do backup, file access etc
{
  flake.modules.nixos.iphone = {pkgs, ...}: {
    services.usbmuxd.enable = true;
    environment.systemPackages = with pkgs; [
      libimobiledevice
      ifuse
    ];
  };
}
