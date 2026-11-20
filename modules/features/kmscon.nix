{
  # Renders VT terminals with better graphics
  flake.modules.nixos.kmscon = {
    lib,
    pkgs,
    ...
  }: {
    hardware.graphics.enable = lib.mkDefault true;
    fonts.packages = [pkgs.nerd-fonts.jetbrains-mono];
    services.kmscon = {
      enable = true;
      config = {
        font-name = "JetBrainsMono Nerd Font";
      };
    };
  };
}
