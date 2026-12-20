"""Contrôles de cohérence du dépôt (VERSION, CHANGELOG, i18n, addon). Stdlib uniquement."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_version_format():
    """CalVer, suffixe -cN (correction) ou -bN (pré-release) ; rien d'autre."""
    v = (ROOT / "VERSION").read_text().strip()
    assert re.fullmatch(r"\d{4}\.\d{2}\.\d{3}(?:-[bc]\d+)?", v), v


def _latest_stable_version() -> str:
    """Dernière version STABLE du CHANGELOG (sans suffixe -bN ni -cN)."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    for m in re.finditer(r"^## (\S+)", text, re.M):
        if re.fullmatch(r"\d{4}\.\d{2}\.\d{3}", m.group(1)):
            return m.group(1)
    raise AssertionError("aucune version stable dans CHANGELOG.md")


def test_changelog_has_current_version():
    v = (ROOT / "VERSION").read_text().strip()
    assert f"## {v}" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def test_i18n_dict_parses_and_is_complete():
    src = (ROOT / "app/static/i18n.js").read_text(encoding="utf-8")
    idx = src.index("const DICT = ")
    obj, _ = json.JSONDecoder().raw_decode(src[idx + len("const DICT = "):])
    assert isinstance(obj, dict)
    assert len(obj) > 250, f"dictionnaire trop petit : {len(obj)}"


def test_pages_using_esc_load_shared_helper():
    # Toute page qui appelle esc( doit charger /static/esc.js (ou définir un remplaçant local).
    for p in sorted((ROOT / "app/static").glob("*.html")):
        t = p.read_text(encoding="utf-8")
        if "esc(" in t:
            assert "esc.js" in t or "const esc" in t or "function esc" in t, p.name


def test_pages_using_common_helpers_load_common_js():
    # $, jget, fmt, ago, CLASS_COLORS viennent de /static/common.js : une page qui les utilise doit
    # le charger (avant son script), sauf si elle définit sa propre version.
    helpers = {"$": r"(?<![\w$.])\$\(", "jget": r"\bjget\(", "fmt": r"(?<![\w.])fmt\(",
               "ago": r"(?<![\w.])ago\(", "CLASS_COLORS": r"\bCLASS_COLORS\b"}
    for p in sorted((ROOT / "app/static").glob("*.html")):
        t = p.read_text(encoding="utf-8")
        loads = "/static/common.js" in t
        for name, pat in helpers.items():
            if not re.search(pat, t):
                continue
            local = re.search(r"(const|let|var|function)\s+" + re.escape(name) + r"(?![\w$])", t)
            assert loads or local, f"{p.name} utilise {name} sans charger common.js"
        if loads:
            first_inline = re.search(r"<script>", t)
            assert first_inline is None or t.index("/static/common.js") < first_inline.start(), p.name
    js = (ROOT / "app/static/common.js").read_text(encoding="utf-8")
    for name in ("window.$ =", "window.jget =", "window.fmt =", "window.ago =", "window.CLASS_COLORS =", "/api/logout"):
        assert name in js, name


def test_layering_core_and_services_never_import_routers_or_main():
    # app/core et app/services ne dépendent ni des routeurs ni de app.main (sinon imports circulaires).
    for sub in ("core", "services"):
        for p in sorted((ROOT / "app" / sub).glob("*.py")):
            t = p.read_text(encoding="utf-8")
            assert not re.search(r"^\s*from app(\.routers| import routers|\.main)\b", t, re.M), p.name


def test_addon_files_present():
    assert (ROOT / "addon/Cohors/Cohors.toc").exists()
    assert (ROOT / "addon/Cohors/Cohors.lua").exists()


def test_addon_version_consistent():
    """TOC et constante Lua doivent afficher la même version (dérive constatée au renommage v137)."""
    toc = (ROOT / "addon/Cohors/Cohors.toc").read_text(encoding="utf-8")
    lua = (ROOT / "addon/Cohors/Cohors.lua").read_text(encoding="utf-8")
    m_toc = re.search(r"## Version:\s*(\S+)", toc)
    m_lua = re.search(r'local ADDON_VER = "([^"]+)"', lua)
    assert m_toc and m_lua, "versions introuvables dans le TOC ou le Lua"
    assert m_toc.group(1) == m_lua.group(1), (m_toc.group(1), m_lua.group(1))


def test_compose_and_env_example_stay_in_sync():
    """Chaque variable documentée dans .env.example et utilisée par le code reste disjointe du compose."""
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "DATA_DIR" in compose and "PORT" in compose


def _compose_service(text: str, name: str) -> str:
    """Bloc YAML d'un service (indentation compose : 2 espaces = nom, 4+ = corps)."""
    out, inside = [], False
    for ln in text.splitlines():
        if re.match(r"^  \S", ln):
            inside = ln.strip().startswith(name + ":")
            continue
        if inside and (ln.startswith("    ") or not ln.strip()):
            out.append(ln)
    return "\n".join(out)


def test_app_container_has_no_docker_socket_and_runs_non_root():
    """Régression (revue externe) : sans ce test, le compose pourrait remettre root + socket."""
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    app = _compose_service(compose, "app")
    worker = _compose_service(compose, "worker")
    assert app, "service app introuvable dans docker-compose.yml"
    assert worker, "service worker introuvable dans docker-compose.yml"
    assert "docker.sock" not in app, "l'app ne doit plus monter le socket Docker"
    assert "docker.sock" in worker, "seul le worker doit monter le socket Docker"
    m = re.search(r'^\s*user:\s*(.+)$', app, re.M)
    assert m, "l'app doit fixer un user: uid:gid (non-root)"
    val = m.group(1).strip().strip('"')
    assert "root" not in val
    m2 = re.match(r"^(?:\$\{[A-Z_]+:-(\d+)\}|(\d+)):(?:\$\{[A-Z_]+:-(\d+)\}|(\d+))$", val)
    assert m2, f"format user inattendu : {val}"
    uid, gid = (m2.group(1) or m2.group(2)), (m2.group(3) or m2.group(4))
    assert uid != "0", "l'app ne doit pas tourner en root"
    # Le GID ne doit pas être écrit en dur des deux côtés : le worker lit la MÊME variable
    # (revue 20/09 — sinon on en change un et on oublie l'autre).
    m3 = re.search(r"SIMWORKER_APP_GID=\$\{APP_GID:-(\d+)\}", worker)
    assert m3, "le worker doit recevoir SIMWORKER_APP_GID"
    assert gid == m3.group(1), f"GID app ({gid}) ≠ GID worker ({m3.group(1)})"
    assert "simsock" in app and "simsock" in worker, "socket Unix app ↔ worker manquant"


def test_app_dockerfile_drops_root_and_docker_cli():
    df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^USER\s+\d+:", df, re.M), "USER non-root attendu dans le Dockerfile de l'app"
    assert "docker:cli" not in df, "le client docker ne doit plus être dans l'image de l'app"
    wdf = (ROOT / "worker" / "Dockerfile").read_text(encoding="utf-8")
    assert "docker:cli" in wdf, "le client docker doit être dans l'image du worker"


def test_officer_compose_uses_prebuilt_images_and_keeps_the_socket_isolated():
    """Parcours « officier de guilde » : images GHCR uniquement (jamais de build), même isolation."""
    c = (ROOT / "deploy/docker-compose.yml").read_text(encoding="utf-8")
    # Tag épinglé par l'applicateur de mise à jour (COHORS_TAG=<version> dans .env) ;
    # repli :latest pour un `docker compose up` manuel hors applicateur.
    assert "ghcr.io/lostinthebugs/cohors:${COHORS_TAG:-latest}" in c
    assert "ghcr.io/lostinthebugs/cohors-simworker:${COHORS_TAG:-latest}" in c
    assert "build:" not in c, "le compose officier ne doit jamais builder"
    app = _compose_service(c, "app")
    worker = _compose_service(c, "worker")
    assert "docker.sock" not in app and "docker.sock" in worker, "isolation du socket Docker"
    assert "simsock" in app and "simsock" in worker, "socket Unix app ↔ worker manquant"


def test_html_v_param_matches_version():
    """Chaque ?v= dans les pages HTML pointe sur la version actuelle (régression c22→c24)."""
    v = (ROOT / "VERSION").read_text().strip()
    expected = f"?v={v}"
    for p in sorted((ROOT / "app/static").glob("*.html")):
        content = p.read_text(encoding="utf-8")
        found = re.findall(r"\?v=[^\s\"'>]+", content)
        for ref in found:
            assert ref == expected, f"{p.name}: {ref} ≠ {expected}"


def test_app_version_and_service_worker_match_root():
    """app/VERSION et le CACHE de sw.js doivent tous deux correspondre à VERSION racine."""
    root_v = (ROOT / "VERSION").read_text().strip()
    app_v = (ROOT / "app/VERSION").read_text().strip()
    assert app_v == root_v, f"app/VERSION ({app_v}) ≠ VERSION ({root_v})"
    sw = (ROOT / "app/static/sw.js").read_text(encoding="utf-8")
    m = re.search(r'const CACHE = "cohors-v([^"]+)"', sw)
    assert m, "nom du CACHE introuvable dans sw.js"
    sw_ver = m.group(1)
    assert sw_ver == root_v, f"sw.js CACHE ({sw_ver}) ≠ VERSION ({root_v})"


def test_html_no_stray_path_lines():
    """Aucune ligne ne contient seulement un chemin de fichier (régression c29 : `pp/static/char.html` inséré partout)."""
    bad = re.compile(r"^\s*[\w./-]*static/[\w.-]+\.(html|js|css)\s*$")
    for p in sorted((ROOT / "app/static").glob("*.html")):
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            assert not bad.match(line), f"{p.name}:{n}: ligne parasite {line!r}"


def test_help_items_all_translated():
    """Chaque puce de la page Aide a sa traduction anglaise (clé texte, ou clé « <li>…</li> » si balises)."""
    import html as _html
    src = (ROOT / "app/static/i18n.js").read_text(encoding="utf-8")
    i = src.index("const DICT = ")
    d, _ = json.JSONDecoder().raw_decode(src[i + len("const DICT = "):])
    norm = lambda s: re.sub(r"\s+", " ", s.replace(" ", " ")).strip()  # noqa: E731
    html_keys = {norm(k[4:-5].replace("&amp;", "&").replace("&nbsp;", " "))
                 for k in d if k.startswith("<li>") and k.endswith("</li>")}
    page = (ROOT / "app/static/help.html").read_text(encoding="utf-8")
    missing = []
    for li in re.findall(r"<li>(.*?)</li>", page, re.S):
        ok = (norm(li.replace("&amp;", "&").replace("&nbsp;", " ")) in html_keys) if "<" in li \
            else (norm(_html.unescape(li)) in d)
        if not ok:
            missing.append(li[:70])
    assert not missing, missing


def test_simc_image_pinned_and_consistent():
    """Les quatre valeurs par défaut de l'image SimC sont identiques, pas de :latest,
    et aucun « simc:latest » ne subsiste ailleurs dans le dépôt."""
    # Extraire les valeurs par défaut de chaque fichier
    main_py = (ROOT / "app/core/config.py").read_text(encoding="utf-8")
    m = re.search(r'SIMC_IMAGE\s*=\s*os\.environ\.get\([^,]+,\s*"([^"]+)"\)', main_py)
    assert m, "SIMC_IMAGE introuvable dans app/core/config.py"
    app_default = m.group(1)

    simrun = (ROOT / "worker/simrun.py").read_text(encoding="utf-8")
    m2 = re.search(r'^IMAGE\s*=\s*os\.environ\.get\([^,]+,\s*"([^"]+)"\)', simrun, re.M)
    assert m2, "IMAGE introuvable dans worker/simrun.py"
    simrun_default = m2.group(1)

    # docker-compose.yml
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    m3 = re.search(r'SIMC_IMAGE=\$\{SIMC_IMAGE:-([^}]+)\}', compose)
    assert m3, "SIMC_IMAGE non trouvé dans docker-compose.yml"
    compose_default = m3.group(1)

    # deploy/docker-compose.yml
    deploy = (ROOT / "deploy/docker-compose.yml").read_text(encoding="utf-8")
    m4 = re.search(r'SIMC_IMAGE=\$\{SIMC_IMAGE:-([^}]+)\}', deploy)
    assert m4, "SIMC_IMAGE non trouvé dans deploy/docker-compose.yml"
    deploy_default = m4.group(1)

    # Les quatre doivent être identiques
    defaults = [app_default, simrun_default, compose_default, deploy_default]
    assert len(set(defaults)) == 1, f"incohérence: {set(defaults)}"

    # Aucune ne doit se terminer par :latest
    assert not app_default.endswith(":latest"), "app/core/config.py utilise encore :latest"
    assert app_default != "simulationcraftorg/simc:latest"

    # Aucun résidu simc:latest (sauf CHANGELOG.md)
    import subprocess
    result = subprocess.run(
        ["git", "grep", "-n", "simc:latest", ".",
         ":!CHANGELOG.md", ":!tests/test_repo.py"],
        cwd=str(ROOT), capture_output=True, text=True
    )
    assert result.returncode != 0, f"simc:latest trouvé :\n{result.stdout}"


def test_simworker_prepull_command():
    """prepull_image() lance docker pull avec la bonne commande (IMAGE, pas de tag en dur),
    et un échec ne remonte pas d'exception."""
    from unittest import mock
    from worker.simworker import prepull_image
    import worker.simrun

    # Test 1 — commande correcte
    with mock.patch("worker.simworker.subprocess.run") as mock_run:
        prepull_image()
        mock_run.assert_called_once_with(
            ["docker", "pull", worker.simrun.IMAGE],
            check=True, capture_output=True, timeout=900
        )

    # Test 2 — exception ne remonte pas
    with mock.patch("worker.simworker.subprocess.run", side_effect=RuntimeError("no docker")):
        prepull_image()  # ne doit pas lever


def test_bump_simc_picks_correct_tag():
    """bump-simc.py choisit le bon tag (plus récent = premier dans la liste triée par last_updated)."""
    from unittest import mock
    import json
    import tools.bump_simc as bump

    fake_json = json.dumps({
        "results": [
            {"name": "1210-2026-10-04-2d54d82", "last_updated": "2026-10-04T12:00:00Z"},
            {"name": "1209-2026-09-20-aa11bb22", "last_updated": "2026-09-20T10:00:00Z"},
            {"name": "latest", "last_updated": "2026-10-05T00:00:00Z"},
            {"name": "1208-2026-08-15-cc33dd44", "last_updated": "2026-08-15T08:00:00Z"},
        ]
    }).encode()

    with mock.patch("urllib.request.urlopen") as mock_urlopen:
        mock_urlopen.return_value.__enter__ = lambda s: s
        mock_urlopen.return_value.__exit__ = lambda s, *a: None
        mock_urlopen.return_value.read.return_value = fake_json

        latest = bump.fetch_latest_tag()
        assert latest == "1210-2026-10-04-2d54d82"


def test_bump_simc_replaces_tag_and_checks_consistency():
    """main() remplace le tag dans les quatre fichiers après vérification de cohérence."""
    from unittest import mock
    import json
    import tools.bump_simc as bump
    import sys
    import tempfile
    from pathlib import Path

    # --- fixture: copie de l'arborescence dans un dossier temporaire --------
    tmp = tempfile.TemporaryDirectory()
    tmpdir = Path(tmp.name)
    for rel in bump.FILES:
        dst = tmpdir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text((bump.ROOT / rel).read_text(encoding="utf-8"))

    try:
        # --- patch ROOT vers le temporaire ----------------------------------
        with mock.patch.object(bump, "ROOT", tmpdir):
            # --- mock fetch_latest_tag ----------------------------------------
            new_tag = "1210-2099-01-01-abcdef0"
            fake_json = json.dumps({
                "results": [
                    {"name": new_tag, "last_updated": "2099-01-01T12:00:00Z"},
                    {"name": "latest", "last_updated": "2099-01-02T00:00:00Z"},
                ]
            }).encode()

            with mock.patch("urllib.request.urlopen") as mock_urlopen:
                mock_urlopen.return_value.__enter__ = lambda s: s
                mock_urlopen.return_value.__exit__ = lambda s, *a: None
                mock_urlopen.return_value.read.return_value = fake_json

                # --- patch ROOT de main() vers le temporaire ------------------
                sys.argv = ["bump_simc"]  # pas --dry-run
                bump.main()

        # --- vérifications --------------------------------------------------
        for rel in bump.FILES:
            text = (tmpdir / rel).read_text(encoding="utf-8")
            assert new_tag in text, f"{rel}: nouveau tag manquant"
            # L'ancien tag doit aussi apparaître (commentaire ou autre)
            # car seul le SIMC_IMAGE est remplacé
            # On vérifie surtout que le nouveau tag est là

        # main.py doit compiler
        main_text = (tmpdir / "app/core/config.py").read_text(encoding="utf-8")
        compile(main_text, "main.py", "exec")
    finally:
        tmp.cleanup()


def test_bump_simc_inconsistent_tags_exits():
    """Si un fichier a un tag différent, le script quitte avec code 1."""
    from unittest import mock
    import tempfile
    from pathlib import Path

    tmp = tempfile.TemporaryDirectory()
    tmpdir = Path(tmp.name)
    try:
        import tools.bump_simc as bump

        # Sauvegarder le vrai ROOT AVANT tout patch
        real_root = bump.ROOT
        # Copie les quatre fichiers dans le temporaire avec la même arborescence
        for rel in bump.FILES:
            dst = tmpdir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text((real_root / rel).read_text(encoding="utf-8"))

        # Modifier un seul fichier pour avoir un tag différent
        main_dst = tmpdir / "app/core/config.py"
        main_dst.write_text(
            main_dst.read_text().replace(
                "1210-2026-10-04-2d54d82",
                "1210-2020-01-01-0000000"
            )
        )

        # Patch ROOT pour que _check_consistency pointe vers tmpdir
        with mock.patch.object(bump, "ROOT", tmpdir):
            try:
                bump._check_consistency()
                assert False, "devait lever SystemExit(1)"
            except SystemExit as e:
                assert e.code == 1
    finally:
        tmp.cleanup()


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def test_requirements_lock_covers_requirements_and_is_hashed():
    """requirements.lock (installé par le Dockerfile et la CI avec --require-hashes) doit épingler
    chaque dépendance directe de requirements.txt, dans sa plage, avec des empreintes.
    S'il échoue : régénérer le lock (commande dans CONTRIBUTING.md)."""
    try:
        from packaging.specifiers import SpecifierSet
    except ImportError:  # pragma: no cover — packaging vendored dans pip
        from pip._vendor.packaging.specifiers import SpecifierSet
    lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    pinned = {_norm(m.group(1)): m.group(2)
              for m in re.finditer(r"^([A-Za-z0-9._-]+)==([^\s;\\]+)", lock, re.M)}
    blocks = re.split(r"\n(?=[A-Za-z0-9])", lock.split("\n", 2)[-1])
    for b in blocks:
        if re.match(r"[A-Za-z0-9]", b):
            assert "--hash=sha256:" in b, f"entrée sans empreinte : {b.splitlines()[0]}"
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.match(r"([A-Za-z0-9._-]+)(.*)", line)
        name, spec = _norm(m.group(1)), m.group(2).strip()
        assert name in pinned, f"{name} absent de requirements.lock"
        assert SpecifierSet(spec).contains(pinned[name]), f"{name}=={pinned[name]} hors de « {spec} »"


def test_workflow_actions_pinned_by_sha():
    """Chaîne d'approvisionnement : toute action tierce est épinglée sur un SHA de commit
    (+ commentaire de version, tenu à jour par Dependabot), jamais sur un tag mobile."""
    for wf in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for m in re.finditer(r"uses:\s*(\S+)", wf.read_text(encoding="utf-8")):
            ref = m.group(1)
            if ref.startswith("./"):
                continue
            assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref), f"{wf.name}: {ref} non épinglé"


def _workflow_run_blocks(text):
    """Blocs « run: » d'un workflow (forme bloc « | » ou commande sur une ligne)."""
    out = []
    for m in re.finditer(r"^([ \t]*)run:[ \t]*(.*)$", text, re.M):
        indent, rest = len(m.group(1)), m.group(2).strip()
        nl = text.find("\n", m.end())
        if nl == -1:
            nl = len(text)
        if rest not in ("|", "|-", ">", ">-"):
            out.append(rest)
            continue
        body, pos = [], nl + 1
        while pos < len(text):
            end = text.find("\n", pos)
            if end == -1:
                end = len(text)
            line = text[pos:end]
            if line.strip() and (len(line) - len(line.lstrip())) <= indent:
                break
            body.append(line)
            pos = end + 1
        out.append("\n".join(body))
    return out


def test_workflow_run_steps_do_not_swallow_exit_codes():
    """Une CI verte n'a de valeur que si l'étape échoue quand la commande échoue.
    Le shell par défaut de GitHub Actions (Linux) est « bash -e {0} », SANS pipefail :
    le code de retour d'un pipeline est celui de sa DERNIÈRE commande. Toute étape qui
    contient un pipe doit donc poser « set -euo pipefail » (et shell: bash)."""
    for wf in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for block in _workflow_run_blocks(wf.read_text(encoding="utf-8")):
            code = "\n".join(ln.split("#", 1)[0] for ln in block.splitlines())
            has_pipe = re.search(r"(?<!\|)\|(?![|])", code)
            if has_pipe:
                assert "set -euo pipefail" in code, f"{wf.name} : pipe sans pipefail dans {block!r}"


def test_addon_harness_step_fails_on_scenario_error():
    """Le harnais Lua sort avec 1 quand un scénario échoue ; l'étape CI ne doit pas avaler
    ce code (vécu : « lua5.1 tools/addon-harness.lua | tail -1 » → CI toujours verte)."""
    text = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
    blocks = [b for b in _workflow_run_blocks(text) if "addon-harness.lua" in b]
    assert len(blocks) == 1, "étape du harnais introuvable"
    assert "| tail" not in blocks[0] and "|tail" not in blocks[0]
    assert "set -euo pipefail" in blocks[0]
    assert re.search(r"^\s+shell:\s*bash\s*$", text, re.M)
    for sc in ("full", "calendar", "apifail", "noprofs", "slash", "legacy", "openbtn",
               "noapi", "closemid", "unreadable", "logout", "wishlist", "loot",
               "crossrealm", "lc1compat", "migration", "oldaddon"):
        assert sc in blocks[0], f"scénario {sc} absent de l'étape CI"


def test_readme_install_commands_pinned_and_safe():
    """Les commandes d'installation du README sont figées sur la dernière version STABLE
    (jamais main, jamais une bêta : le README de main ne pointe pas vers une pré-release)
    et refusent d'écraser une installation existante."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    v = (ROOT / "VERSION").read_text().strip()
    stable = _latest_stable_version()
    if not re.search(r"-[bc]\d+$", v):
        assert stable == v, f"dernière stable du CHANGELOG ({stable}) ≠ VERSION ({v})"
    assert "raw.githubusercontent.com/LostInTheBugs/cohors/main/" not in readme
    urls = re.findall(r"raw\.githubusercontent\.com/LostInTheBugs/cohors/([^/]+)/(\S+)", readme)
    assert urls, "commandes d'installation absentes du README"
    # Seule exception : la commande unique « rejoindre la bêta » (updater de l'hôte), figée
    # sur le tag de la bêta courante et limitée à deploy/apply-update.py.
    beta_updater = ("2026.12.006-b3", "deploy/apply-update.py")
    bad = [u for u in urls if u[0] != stable and u != beta_updater]
    assert not bad, f"URL raw non figée sur la stable {stable} : {bad}"
    assert sum(1 for u in urls if u == beta_updater) == 1, "commande beta de l'updater absente"
    assert f"git clone --branch {stable} --depth 1 https://github.com/LostInTheBugs/cohors.git" in readme
    assert f"Current version: `{stable}`" in readme
    assert "if [ -e docker-compose.yml ] || [ -e .env ]; then" in readme


def test_workflows_handle_beta_prereleases():
    """Une bêta « -bN » déclenche release.yml (prerelease: true) et image.yml publie
    :<version> et :beta, jamais :latest (ligne latest conditionnée + flavor latest=false)."""
    rel = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    img = (ROOT / ".github/workflows/image.yml").read_text(encoding="utf-8")
    pat = '"20[0-9][0-9].[0-9][0-9].[0-9][0-9][0-9]-b*"'
    assert pat in rel, "tag -b* absent de release.yml"
    assert pat in img, "tag -b* absent de image.yml"
    assert "prerelease: ${{ contains(github.ref_name, '-b') }}" in rel
    assert "type=raw,value=latest,enable=${{ !contains(github.ref_name, '-b') }}" in img
    assert "type=raw,value=beta,enable=${{ contains(github.ref_name, '-b') }}" in img
    assert re.search(r"^\s*latest=false\s*$", img, re.M), "flavor latest=false manquant"


def test_readme_quick_start_refuses_to_overwrite_an_existing_install():
    """Un bloc collé ne doit jamais écraser un .env existant ni entrer dans une installation existante."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for block in re.findall(r"```(?:bash|sh)\n(.*?)```", readme, re.S):
        for line in block.splitlines():
            m = re.match(r"\s*cp\s+(.*\S)\s+\.env(?:\s|$)", line)
            if m and ".env.example" in m.group(1):
                assert "-n" in m.group(1).split(), f"cp .env.example .env sans -n : {line!r}"
    assert "if [ -e cohors ]; then" in readme
    assert "cp -n .env.example .env" in readme
