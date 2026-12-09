{
  inputs,
  self,
  ...
}: {
  perSystem = {
    pkgs,
    lib,
    self',
    ...
  }: {
    packages.myghostty = inputs.wrapper-modules.wrappers.ghostty.wrap ({
      config,
      lib,
      ...
    }: {
      inherit pkgs;
      settings.custom-shader = "${pkgs.fetchurl {
        name = "ghostty-cursor-warp.glsl";
        url = "https://raw.githubusercontent.com/sahaj-b/cursor-shaders/9ad9158a93c0de0c045e1c6b27df37da698bc8af/ghostty/cursor_warp.glsl";
        hash = "sha256-WJ9x9TfO6JCgfkCPE9Bi/32T3m2fdCyE5L3mEExdUfs=";
      }}";
      settings.custom-shader-animation = true;

      # Preserve upstream defaults and their flags. Escape's search action is
      # performable-only; +list-keybinds/+show-config omit that flag. Recreating
      # their listing would consume Escape even when no terminal search is active.
      settings.keybind = [
        # Tabs: creation, closing, navigation, and numbered selection.
        "ctrl+shift+t=unbind"
        "ctrl+shift+w=unbind"
        "ctrl+shift+tab=unbind"
        "ctrl+tab=unbind"
        "ctrl+shift+arrow_left=unbind"
        "ctrl+shift+arrow_right=unbind"
        "ctrl+page_up=unbind"
        "ctrl+page_down=unbind"
        "alt+digit_1=unbind"
        "alt+1=unbind"
        "alt+digit_2=unbind"
        "alt+2=unbind"
        "alt+digit_3=unbind"
        "alt+3=unbind"
        "alt+digit_4=unbind"
        "alt+4=unbind"
        "alt+digit_5=unbind"
        "alt+5=unbind"
        "alt+digit_6=unbind"
        "alt+6=unbind"
        "alt+digit_7=unbind"
        "alt+7=unbind"
        "alt+digit_8=unbind"
        "alt+8=unbind"
        "alt+9=unbind"

        # Splits: creation, navigation, resizing, and zoom.
        "ctrl+shift+o=unbind"
        "ctrl+shift+e=unbind"
        "super+ctrl+[=unbind"
        "super+ctrl+]=unbind"
        "ctrl+alt+arrow_up=unbind"
        "ctrl+alt+arrow_down=unbind"
        "ctrl+alt+arrow_left=unbind"
        "ctrl+alt+arrow_right=unbind"
        "super+ctrl+shift+arrow_up=unbind"
        "super+ctrl+shift+arrow_down=unbind"
        "super+ctrl+shift+arrow_left=unbind"
        "super+ctrl+shift+arrow_right=unbind"
        "ctrl+shift+enter=unbind"
      ];

      # The upstream wrapper disables host config by default. Keep it writable
      # for Noctalia's theme hook, then apply our keybinding policy afterward.
      addFlag = lib.mkForce [
        "--config-default-files=true"
        "--config-file=${config.constructFiles.ghosttyConfig.path}"
      ];
    });
    apps.myghostty = {
      type = "app";
      program = lib.getExe self'.packages.myghostty;
    };
  };

  flake.modules.nixos.ghostty = {pkgs, ...}: {
    environment.systemPackages = [self.packages.${pkgs.stdenv.hostPlatform.system}.myghostty];
    environment.sessionVariables.TERMINAL = "ghostty";
    xdg.terminal-exec = {
      enable = true;
      settings.default = ["com.mitchellh.ghostty.desktop"];
    };

    # KIO uses kdeglobals for both Open Terminal Here and Terminal=true launchers.
    # Start a fresh Ghostty process so Dolphin's working directory is preserved.
    environment.etc."xdg/kdeglobals".text = ''
      [General]
      TerminalApplication=ghostty --gtk-single-instance=false --working-directory=inherit
    '';
  };
}
