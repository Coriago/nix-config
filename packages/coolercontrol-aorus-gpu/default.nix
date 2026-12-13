{
  coolercontrol,
  lib,
  makeWrapper,
  python3,
  stdenvNoCC,
  # CoolerControl's default plugin folder; the daemon lets the plugin write state here.
  pluginDir ? "/var/lib/coolercontrol/plugins/aorus-gpu",
}: let
  python = python3.withPackages (ps: [ps.grpcio ps.protobuf ps.pillow]);
  protoc = python3.withPackages (ps: [ps.grpcio-tools]);
in
  stdenvNoCC.mkDerivation (finalAttrs: {
    pname = "coolercontrol-aorus-gpu";
    version = "0.1.0";

    src = lib.fileset.toSource {
      root = ./.;
      fileset = lib.fileset.unions [./aorus_gpu_plugin.py ./manifest.toml];
    };

    nativeBuildInputs = [makeWrapper protoc];

    # Stubs from the daemon's own protos, so the plugin speaks the packaged daemon's version.
    buildPhase = ''
      runHook preBuild
      protos=${coolercontrol.coolercontrold.src}/coolercontrold/daemon/resources/proto
      mkdir gen
      python -m grpc_tools.protoc -I "$protos" --python_out=gen --grpc_python_out=gen \
        $(find "$protos" -name '*.proto')
      runHook postBuild
    '';

    installPhase = ''
      runHook preInstall
      lib=$out/lib/coolercontrol-aorus-gpu
      mkdir -p $lib
      cp -r gen/coolercontrol aorus_gpu_plugin.py $lib/
      makeWrapper ${lib.getExe python} $out/bin/coolercontrol-aorus-gpu \
        --add-flags $lib/aorus_gpu_plugin.py
      install -Dm644 manifest.toml $out/share/coolercontrol-aorus-gpu/manifest.toml
      substituteInPlace $out/share/coolercontrol-aorus-gpu/manifest.toml \
        --subst-var out --subst-var-by version ${finalAttrs.version} \
        --subst-var-by stateDir ${pluginDir}
      runHook postInstall
    '';

    passthru = {inherit pluginDir;};

    meta = {
      description = "CoolerControl plugin for the GIGABYTE AORUS RTX 30 LCD Edge View and RGB";
      license = lib.licenses.mit;
      mainProgram = "coolercontrol-aorus-gpu";
      platforms = lib.platforms.linux;
    };
  })
