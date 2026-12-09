{
  flake.modules.nixos.nvidia = {config, lib, ...}: let
    # Prefer a stable NVIDIA driver
    nvidiaPackage = config.boot.kernelPackages.nvidiaPackages.latest;
    # nvidiaPackage = config.boot.kernelPackages.nvidiaPackages.;
  in {
    # Video drivers configuration for Xorg and Wayland
    services.xserver.videoDrivers = ["nvidia"];

    # Enable NVIDIA-specific options
    hardware.nvidia = {
      open = true;
      modesetting.enable = true;
      powerManagement.enable = true;
      powerManagement.finegrained = lib.mkDefault false;
      package = nvidiaPackage;
    };

    hardware.graphics = {
      enable = true;
      enable32Bit = true;
    };

    nixpkgs.config.nvidia.acceptLicense = true;
  };
}
