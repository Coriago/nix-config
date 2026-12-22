{config, ...}: {
  meta.hosts.heliosdesk = {
    username = "helios";
    stateVersion = "26.05";
  };

  configurations.nixos.heliosdesk = {
    imports = with config.flake.modules.nixos; [
      base
      development
      workstation
      boot
      nvidia
      local-llm
      cachyos-kernel
      gaming
      rgb-cooling
    ];

    liveConfig.enable = true;

    # Run and build arm64 binaries through QEMU.
    boot.binfmt.emulatedSystems = ["aarch64-linux"];
  };
}
