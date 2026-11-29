{
  flake.modules.nixos.printing = {pkgs, ...}: {
    services.ipp-usb.enable = true;
    services.system-config-printer.enable = true;

    services.printing = {
      enable = true;
      drivers = [pkgs.hplip];
    };
  };
}
