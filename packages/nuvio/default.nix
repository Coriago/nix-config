{ appimageTools, fetchurl, lib }:
appimageTools.wrapType2 (finalAttrs: {
  pname = "nuvio";
  version = "0.1.44-beta";

  src = fetchurl {
    url = "https://github.com/NuvioMedia/NuvioDesktop/releases/download/0.1.44-beta/Nuvio-Linux-x86_64-0.1.44-beta.AppImage";
    sha256 = "42d391f08e76a0c58fa7078a5cfafe39e06e0e40030df111155eeba31a690809";
  };

  extraPkgs = pkgs: [ pkgs.mpv-unwrapped pkgs.webkitgtk_4_1 ];

  extraInstallCommands = ''
    install -Dm444 ${finalAttrs.contents}/Nuvio.desktop $out/share/applications/Nuvio.desktop
    substituteInPlace $out/share/applications/Nuvio.desktop \
      --replace-fail 'Exec=AppRun %u' "Exec=$out/bin/nuvio %u"
    install -Dm444 ${finalAttrs.contents}/Nuvio.png $out/share/icons/hicolor/256x256/apps/Nuvio.png
  '';

  meta = {
    description = "Nuvio desktop media player (beta)";
    homepage = "https://github.com/NuvioMedia/NuvioDesktop";
    license = lib.licenses.gpl3Only;
    platforms = [ "x86_64-linux" ];
    mainProgram = "nuvio";
  };
})
