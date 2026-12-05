#!/usr/bin/env python3
"""MineWeb Launcher v3 - interface web local. Uso: python3 launcher.py (abre http://127.0.0.1:8765)
Recursos: NeoForge/Fabric, mods via Modrinth e CurseForge, login Microsoft por device code (funciona no
celular também), lista de servers com ping e entrada direta, Java automático, todas as versões do Minecraft,
modo Phantom (apaga tudo que foi baixado, com backup/restauração por código de 5 caracteres), e no Android
(Pydroid) a interface roda normalmente mas o jogo em si não inicia (precisa de PojavLauncher/Zalith; aqui dá
para baixar os mods e exportar a pasta pronta). Só precisa de Python 3.8+."""
import json, os, platform, subprocess, threading, hashlib, uuid, zipfile, tarfile, webbrowser, re
import shutil, socket, struct, time, urllib.parse, urllib.error
import urllib.request as U
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.join(os.path.expanduser("~"), ".mineweb")
ANDROID = "ANDROID_ROOT" in os.environ or os.path.exists("/system/build.prop")
if ANDROID and os.access("/storage/emulated/0", os.W_OK):
    ROOT = "/storage/emulated/0/MineWeb"  # pasta visível para copiar mods ao Pojav/Zalith
PORT, LAST, UA = 8765, "1.21.11", "MineWeb/2.0"
OS = {"Windows": "windows", "Darwin": "osx"}.get(platform.system(), "linux")
M = platform.machine().lower()
ARCH = "arm64" if M in ("arm64", "aarch64") else ("x86" if M in ("i386", "i686", "x86") else "x86_64")
S = {"msg": "Pronto", "pct": 0, "busy": False, "err": ""}
L = {"state": "", "code": "", "url": "", "err": ""}
CFG = {"cf_key": "", "client_id": "", "servers": [], "nick": "", "ram": 4, "java": "", "acc": None}
MS = "https://login.microsoftonline.com/consumers/oauth2/v2.0"
CF = os.path.join(ROOT, "config.json")


def save():
    os.makedirs(ROOT, exist_ok=True)
    json.dump(CFG, open(CF, "w"))


def get(url, h=None):
    return U.urlopen(U.Request(url, headers=dict({"User-Agent": UA}, **(h or {}))), timeout=30).read()


def post(url, data, js=True):
    b = json.dumps(data).encode() if js else urllib.parse.urlencode(data).encode()
    hd = {"Content-Type": "application/json" if js else "application/x-www-form-urlencoded",
          "Accept": "application/json", "User-Agent": UA}
    try:
        return json.loads(U.urlopen(U.Request(url, b, hd), timeout=30).read())
    except urllib.error.HTTPError as e:
        try:
            r = json.loads(e.read() or b"{}")
        except Exception:
            r = {}
        r["_http"] = e.code
        return r


def fetch(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "wb") as f:
        f.write(get(url))
    os.replace(path + ".part", path)


# ---------- login Microsoft (device code) ----------
def chain(ms, rf):
    x = post("https://user.auth.xboxlive.com/user/authenticate", {
        "Properties": {"AuthMethod": "RPS", "SiteName": "user.auth.xboxlive.com", "RpsTicket": "d=" + ms},
        "RelyingParty": "http://auth.xboxlive.com", "TokenType": "JWT"})
    xs = post("https://xsts.auth.xboxlive.com/xsts/authorize", {
        "Properties": {"SandboxId": "RETAIL", "UserTokens": [x.get("Token", "")]},
        "RelyingParty": "rp://api.minecraftservices.com/", "TokenType": "JWT"})
    if "Token" not in xs:
        raise Exception("Xbox recusou a conta (XErr %s). Verifique idade/região da conta." % xs.get("XErr"))
    mc = post("https://api.minecraftservices.com/authentication/login_with_xbox", {
        "identityToken": "XBL3.0 x=%s;%s" % (x["DisplayClaims"]["xui"][0]["uhs"], xs["Token"])})
    if "access_token" not in mc:
        raise Exception("Minecraft recusou o login: %s" % (mc.get("errorMessage") or mc.get("error") or mc))
    try:
        p = json.loads(get("https://api.minecraftservices.com/minecraft/profile",
                           {"Authorization": "Bearer " + mc["access_token"]}))
    except Exception:
        raise Exception("Esta conta não possui Minecraft Java Edition.")
    return {"name": p["name"], "id": p["id"], "mc": mc["access_token"],
            "exp": time.time() + mc.get("expires_in", 3600), "refresh": rf}


def login():
    c = CFG["client_id"]
    L.update(state="", err="", code="")
    if not c:
        return L.update(state="err", err="Defina o Client ID em Configurações.")
    r = post(MS + "/devicecode", {"client_id": c, "scope": "XboxLive.signin offline_access"}, False)
    if "user_code" not in r:
        return L.update(state="err", err=r.get("error_description", "falha ao iniciar login")[:200])
    L.update(state="wait", code=r["user_code"], url=r["verification_uri"])
    end = time.time() + r["expires_in"]
    while time.time() < end:
        time.sleep(r.get("interval", 5))
        t = post(MS + "/token", {"client_id": c, "device_code": r["device_code"],
                                 "grant_type": "urn:ietf:params:oauth:grant-type:device_code"}, False)
        if "access_token" in t:
            try:
                CFG["acc"] = chain(t["access_token"], t["refresh_token"])
                save()
                return L.update(state="ok")
            except Exception as e:
                return L.update(state="err", err=str(e))
        if t.get("error") != "authorization_pending":
            return L.update(state="err", err=t.get("error_description", "erro")[:200])
    L.update(state="err", err="Tempo esgotado.")


def fresh():
    a = CFG.get("acc")
    if not a:
        return None
    if a["exp"] > time.time() + 300:
        return a
    t = post(MS + "/token", {"client_id": CFG["client_id"], "grant_type": "refresh_token",
                             "refresh_token": a["refresh"], "scope": "XboxLive.signin offline_access"}, False)
    if "access_token" not in t:
        raise Exception("Sessão expirou. Entre com a Microsoft de novo.")
    CFG["acc"] = chain(t["access_token"], t.get("refresh_token", a["refresh"]))
    save()
    return CFG["acc"]


# ---------- ping de servidor ----------
def vi(n):
    o = b""
    while True:
        b = n & 127
        n >>= 7
        o += bytes([b | (128 if n else 0)])
        if not n:
            return o


def rv(s):
    n = 0
    for i in range(5):
        b = s.recv(1)[0]
        n |= (b & 127) << (7 * i)
        if not b & 128:
            return n


def ping(addr):
    h, _, p = addr.partition(":")
    p = int(p or 25565)
    t = time.time()
    s = socket.create_connection((h, p), timeout=4)
    hb = b"\x00" + vi(765) + vi(len(h)) + h.encode() + struct.pack(">H", p) + b"\x01"
    s.sendall(vi(len(hb)) + hb + b"\x01\x00")
    rv(s)
    rv(s)
    n, buf = rv(s), b""
    while len(buf) < n:
        c = s.recv(n - len(buf))
        if not c:
            break
        buf += c
    ms = int((time.time() - t) * 1000)
    j = json.loads(buf)
    d = j.get("description", "")
    if isinstance(d, dict):
        d = d.get("text", "") + "".join(e.get("text", "") for e in d.get("extra", []))
    return {"online": 1, "motd": re.sub("§.", "", d)[:80], "players": j["players"]["online"],
            "max": j["players"]["max"], "ver": j["version"]["name"], "ms": ms}


# ---------- mods (Modrinth) ----------
def mr(path):
    return json.loads(get("https://api.modrinth.com/v2" + path))


def mod_install(pid, v, loader, seen):
    seen.add(pid)
    q = urllib.parse.urlencode({"game_versions": json.dumps([v]), "loaders": json.dumps([loader])})
    r = mr("/project/%s/version?%s" % (pid, q))
    if not r:
        raise Exception("Nenhuma versão desse mod para %s %s." % (loader, v))
    f = next((x for x in r[0]["files"] if x.get("primary")), r[0]["files"][0])
    name = os.path.basename(f["filename"])
    fetch(f["url"], os.path.join(instdir(loader, v), "mods", name))
    out = [name]
    for dep in r[0].get("dependencies", []):
        if dep.get("dependency_type") == "required" and dep.get("project_id") and dep["project_id"] not in seen:
            try:
                out += mod_install(dep["project_id"], v, loader, seen)
            except Exception:
                pass
    return out


# ---------- mods (CurseForge) ----------
LT = {"fabric": 4, "neoforge": 6}


def cf(path, **q):
    if not CFG["cf_key"]:
        raise Exception("Cole sua API key do CurseForge em Configurações (grátis em console.curseforge.com).")
    return json.loads(get("https://api.curseforge.com/v1" + path + ("?" + urllib.parse.urlencode(q) if q else ""),
                          {"x-api-key": CFG["cf_key"], "Accept": "application/json"}))


def cf_search(qs, v, loader, offset=0):
    r = cf("/mods/search", gameId=432, classId=6, searchFilter=qs, gameVersion=v,
           modLoaderType=LT[loader], pageSize=50, index=offset, sortField=2, sortOrder="desc")
    items = [{"id": m["id"], "title": m["name"], "desc": m["summary"]} for m in r["data"]]
    total = r.get("pagination", {}).get("totalCount", offset + len(items))
    return items, total


def cf_install(mid, v, loader, seen):
    mid = int(mid)
    seen.add(mid)
    fs = [f for f in cf("/mods/%d/files" % mid, gameVersion=v, modLoaderType=LT[loader], pageSize=20)["data"]
          if f.get("isAvailable", True)]
    if not fs:
        raise Exception("Nenhum arquivo desse mod para %s %s." % (loader, v))
    f = max(fs, key=lambda x: x["fileDate"])
    if not f.get("downloadUrl"):
        raise Exception("O autor bloqueou download por apps de terceiros. Baixe '%s' em curseforge.com e coloque na pasta mods." % f["displayName"])
    name = os.path.basename(f["fileName"])
    fetch(f["downloadUrl"], os.path.join(instdir(loader, v), "mods", name))
    out = [name]
    for dep in f.get("dependencies", []):
        if dep.get("relationType") == 3 and dep["modId"] not in seen:
            try:
                out += cf_install(dep["modId"], v, loader, seen)
            except Exception:
                pass
    return out


# ---------- modo Phantom ----------
import random
import string as _s

PH_KEEP = {"config.json", "backups", "backups.json"}


def _bkdir():
    p = os.path.join(ROOT, "backups")
    os.makedirs(p, exist_ok=True)
    return p


def phantom_backup():
    """Guarda a pasta de instâncias (mods, saves, config dos mods) num arquivo com um código de 5 caracteres."""
    src = os.path.join(ROOT, "instances")
    if not os.path.isdir(src) or not os.listdir(src):
        raise Exception("Não há mods ou instâncias para guardar ainda.")
    for _ in range(50):
        code = "".join(random.choices(_s.ascii_uppercase + _s.digits, k=5))
        zp = os.path.join(_bkdir(), code + ".zip")
        if not os.path.exists(zp):
            break
    else:
        raise Exception("Não consegui gerar um código livre, tente de novo.")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for r, _d, fs in os.walk(src):
            for f in fs:
                p = os.path.join(r, f)
                z.write(p, os.path.relpath(p, src))
    return code


def phantom_restore(code):
    code = re.sub(r"[^A-Za-z0-9]", "", code).upper()[:5]
    zp = os.path.join(_bkdir(), code + ".zip")
    if not os.path.exists(zp):
        raise Exception("Código não encontrado: " + code)
    dst = os.path.join(ROOT, "instances")
    os.makedirs(dst, exist_ok=True)
    with zipfile.ZipFile(zp) as z:
        z.extractall(dst)
    return True


def phantom_wipe():
    """Apaga tudo que foi baixado (jars, libs, assets, java, instalações, mods ativos). Mantém config e backups salvos."""
    if not os.path.isdir(ROOT):
        return
    for name in os.listdir(ROOT):
        if name in PH_KEEP:
            continue
        p = os.path.join(ROOT, name)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        else:
            try:
                os.remove(p)
            except OSError:
                pass


def export_zip(loader, vid):
    """Compacta a pasta mods (+ config) de uma instância para baixar pelo navegador (útil no Android)."""
    src = instdir(loader, vid)
    if not os.path.isdir(src):
        raise Exception("Essa instância ainda não tem arquivos baixados.")
    buf = os.path.join(ROOT, "_export.zip")
    if os.path.exists(buf):
        os.remove(buf)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for sub in ("mods", "config"):
            d = os.path.join(src, sub)
            if os.path.isdir(d):
                for r, _dd, fs in os.walk(d):
                    for f in fs:
                        p = os.path.join(r, f)
                        z.write(p, os.path.relpath(p, src))
    return buf


# ---------- instalação ----------
def ok(rules):
    if not rules:
        return True
    allowed = False
    for r in rules:
        m = "features" not in r
        o = r.get("os")
        if o and (("name" in o and o["name"] != OS) or ("arch" in o and o["arch"] != ARCH)):
            m = False
        if m:
            allowed = r["action"] == "allow"
    return allowed


def manifest():
    return json.loads(get("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"))["versions"]


def versions():
    return [{"id": x["id"], "type": x["type"]} for x in manifest()]


def maven(name, base):
    g, a, v = name.split(":")[:3]
    p = "%s/%s/%s/%s-%s.jar" % (g.replace(".", "/"), a, v, a, v)
    return base.rstrip("/") + "/" + p, p


def instdir(loader, vid):
    return os.path.join(ROOT, "game" if loader in ("", "vanilla") else "instances/%s-%s" % (loader, vid))


def nf_version(mc):
    p = mc.split(".")
    pre = "%s.%s." % (p[1], p[2] if len(p) > 2 else "0")
    try:
        vs = json.loads(get("https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge"))["versions"]
    except Exception:  # plano B: maven-metadata.xml padrão
        x = get("https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml").decode()
        vs = re.findall(r"<version>([^<]+)</version>", x)
    c = [x for x in vs if x.startswith(pre)]
    st = [x for x in c if "-" not in x]
    if not c:
        raise Exception("NeoForge não existe para o Minecraft %s (suporta 1.20.2 ou mais novo)." % mc)
    return (st or c)[-1]


def install(vid, loader, jcustom):
    v = next(x for x in manifest() if x["id"] == vid)
    vdir = os.path.join(ROOT, "versions", vid)
    fetch(v["url"], os.path.join(vdir, vid + ".json"))
    d = json.load(open(os.path.join(vdir, vid + ".json")))
    java = find_java(d.get("javaVersion", {}).get("majorVersion", 8), jcustom)
    d["_java"], d["_vname"] = java, vid
    jar = os.path.join(vdir, vid + ".jar")
    if loader == "fabric":
        S["msg"] = "Obtendo Fabric..."
        lv = json.loads(get("https://meta.fabricmc.net/v2/versions/loader/" + vid))[0]["loader"]["version"]
        f = json.loads(get("https://meta.fabricmc.net/v2/versions/loader/%s/%s/profile/json" % (vid, lv)))
        d["libraries"] = d["libraries"] + f["libraries"]
        d["mainClass"] = f["mainClass"]
        for k in ("jvm", "game"):
            if "arguments" in d:
                d["arguments"][k] = d["arguments"][k] + f.get("arguments", {}).get(k, [])
    elif loader == "neoforge":
        nv = nf_version(vid)
        nid = "neoforge-" + nv
        nj = os.path.join(ROOT, "versions", nid, nid + ".json")
        if not os.path.exists(nj):
            S["msg"] = "Instalando NeoForge %s (pode demorar)..." % nv
            fetch(d["downloads"]["client"]["url"], jar)
            inst = os.path.join(ROOT, "java", "neoforge-%s-installer.jar" % nv)
            fetch("https://maven.neoforged.net/releases/net/neoforged/neoforge/%s/neoforge-%s-installer.jar" % (nv, nv), inst)
            json.dump({"profiles": {}}, open(os.path.join(ROOT, "launcher_profiles.json"), "w"))
            r = subprocess.run([java, "-jar", inst, "--installClient", ROOT], capture_output=True, text=True)
            if r.returncode or not os.path.exists(nj):
                raise Exception("Falha ao instalar NeoForge: " + (r.stdout + r.stderr)[-300:])
        nf = json.load(open(nj))
        libs = {}
        for l in d["libraries"] + nf["libraries"]:
            p = l["name"].split(":")
            libs[":".join(p[:2] + p[3:])] = l
        d["libraries"] = list(libs.values())
        d["mainClass"] = nf["mainClass"]
        for k in ("jvm", "game"):
            d["arguments"][k] = d["arguments"][k] + nf.get("arguments", {}).get(k, [])
        d["_vname"] = nid
    jobs = [(d["downloads"]["client"]["url"], jar)]
    nat = os.path.join(ROOT, "natives", vid)
    cp, natjars = [], []
    for l in d["libraries"]:
        if not ok(l.get("rules")):
            continue
        dl = l.get("downloads", {})
        if "natives" in l and OS in l["natives"]:
            k = l["natives"][OS].replace("${arch}", "32" if ARCH == "x86" else "64")
            a = dl.get("classifiers", {}).get(k)
            if a:
                p = os.path.join(ROOT, "libraries", a["path"])
                jobs.append((a["url"], p))
                natjars.append(p)
        a = dl.get("artifact")
        if not a and "url" in l:
            u, rel = maven(l["name"], l["url"])
            a = {"url": u, "path": rel}
        if a:
            p = os.path.join(ROOT, "libraries", a["path"])
            jobs.append((a["url"], p))
            cp.append(p)
    ai = d["assetIndex"]
    ip = os.path.join(ROOT, "assets", "indexes", ai["id"] + ".json")
    fetch(ai["url"], ip)
    for h in {o["hash"] for o in json.load(open(ip))["objects"].values()}:
        jobs.append(("https://resources.download.minecraft.net/%s/%s" % (h[:2], h),
                     os.path.join(ROOT, "assets", "objects", h[:2], h)))
    n, done = len(jobs), [0]

    def work(j):
        for t in range(3):
            try:
                fetch(*j)
                break
            except Exception:
                if t == 2:
                    raise
        done[0] += 1
        S["pct"] = int(done[0] * 100 / n)
        S["msg"] = "Baixando arquivos %d/%d" % (done[0], n)

    with ThreadPoolExecutor(12) as ex:
        list(ex.map(work, jobs))
    for p in natjars:
        with zipfile.ZipFile(p) as z:
            for f in z.namelist():
                if not f.startswith("META-INF") and not f.endswith("/"):
                    z.extract(f, nat)
    return d, (cp if loader == "neoforge" else cp + [jar]), nat


def jver(j):
    try:
        o = subprocess.run([j, "-version"], capture_output=True, text=True).stderr
        m = re.search(r'version "(\d+)(?:\.(\d+))?', o)
        a, b = int(m.group(1)), int(m.group(2) or 0)
        return b if a == 1 else a
    except Exception:
        return 0


def find_java(need, custom):
    if custom:
        return custom
    sysj = shutil.which("java") or "java"
    if jver(sysj) >= need:
        return sysj
    n = need if need > 17 else (17 if need > 8 else 8)
    base = os.path.join(ROOT, "java", str(n))
    exe = "java.exe" if OS == "windows" else "java"

    def look():
        for r, _, fs in os.walk(base):
            if exe in fs and os.path.basename(r) == "bin":
                return os.path.join(r, exe)

    if not look():
        S["msg"] = "Baixando Java %d..." % n
        os_ = {"windows": "windows", "osx": "mac", "linux": "linux"}[OS]
        ar = "aarch64" if ARCH == "arm64" else "x64"
        arc = os.path.join(ROOT, "java", "j%d.pkg" % n)
        os.makedirs(base, exist_ok=True)
        fetch("https://api.adoptium.net/v3/binary/latest/%d/ga/%s/%s/jre/hotspot/normal/eclipse" % (n, os_, ar), arc)
        if OS == "windows":
            zipfile.ZipFile(arc).extractall(base)
        else:
            tarfile.open(arc).extractall(base)
            for r, _, fs in os.walk(base):
                if exe in fs:
                    os.chmod(os.path.join(r, exe), 0o755)
        os.remove(arc)
    j = look()
    if not j:
        raise Exception("Não consegui instalar o Java automaticamente. Instale o Java %d manualmente." % n)
    return j


def build(lst, sub):
    out = []
    for a in lst:
        if isinstance(a, dict):
            if not ok(a.get("rules")):
                continue
            a = a["value"]
        for s in ([a] if isinstance(a, str) else a):
            out.append(re.sub(r"\$\{(\w+)\}", lambda m: sub.get(m.group(1), m.group(0)), s))
    return out


def play(vid, loader, nick, ram, java, join):
    try:
        if ANDROID:
            raise Exception("O Minecraft Java não roda no Pydroid. Aqui você baixa os mods; copie a pasta %s para o PojavLauncher/Zalith."
                            % instdir(loader, vid))
        S.update(busy=True, err="", pct=0, msg="Preparando " + vid)
        acc = fresh()
        d, cp, nat = install(vid, loader, java)
        java = d["_java"]
        gd = instdir(loader, vid)
        os.makedirs(gd, exist_ok=True)
        sep = ";" if OS == "windows" else ":"
        if acc:
            name, uid, tok, ut = acc["name"], acc["id"], acc["mc"], "msa"
        else:
            name, tok, ut = nick, "0", "legacy"
            uid = uuid.UUID(bytes=hashlib.md5(("OfflinePlayer:" + nick).encode()).digest(), version=3).hex
        sub = {"auth_player_name": name, "version_name": d["_vname"], "game_directory": gd,
               "assets_root": os.path.join(ROOT, "assets"), "game_assets": os.path.join(ROOT, "assets"),
               "assets_index_name": d["assetIndex"]["id"], "auth_uuid": uid, "auth_access_token": tok,
               "clientid": "", "auth_xuid": "", "user_type": ut, "user_properties": "{}",
               "version_type": d.get("type", "release"), "natives_directory": nat,
               "launcher_name": "MineWeb", "launcher_version": "2", "classpath": sep.join(cp),
               "classpath_separator": sep, "library_directory": os.path.join(ROOT, "libraries")}
        if "arguments" in d:
            jvm, game = build(d["arguments"]["jvm"], sub), build(d["arguments"]["game"], sub)
        else:
            jvm = ["-Djava.library.path=" + nat, "-cp", sub["classpath"]]
            game = build(d["minecraftArguments"].split(), sub)
        if join:
            h, _, p = join.partition(":")
            if "arguments" in d and "quickPlayMultiplayer" in json.dumps(d["arguments"]):
                game += ["--quickPlayMultiplayer", join]
            else:
                game += ["--server", h, "--port", p or "25565"]
        cmd = [java, "-Xmx%dG" % ram] + jvm + [d["mainClass"]] + game
        S.update(msg="Jogando como %s (%s%s)" % (name, vid, " + " + loader if loader not in ("", "vanilla") else ""), pct=100)
        with open(os.path.join(ROOT, "latest.log"), "w") as log:
            subprocess.Popen(cmd, cwd=gd, stdout=log, stderr=subprocess.STDOUT).wait()
        S["msg"] = "Jogo fechado. Pronto para jogar de novo."
    except Exception as e:
        S["err"] = str(e)
    S["busy"] = False


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ct="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", ct + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path == "/api/versions":
                self.send(versions())
            elif u.path == "/api/status":
                self.send({"s": S, "l": L, "acc": (CFG["acc"] or {}).get("name")})
            elif u.path == "/api/state":
                self.send(dict({k: CFG[k] for k in ("cf_key", "client_id", "servers", "nick", "ram", "java")},
                               acc=(CFG["acc"] or {}).get("name"), android=ANDROID))
            elif u.path == "/api/mods/search":
                q = urllib.parse.parse_qs(u.query)
                g = lambda k: q.get(k, [""])[0]
                off = int(g("offset") or 0)
                if g("s") == "cf":
                    items, total = cf_search(g("q"), g("v"), g("loader"), off)
                else:
                    fc = json.dumps([["project_type:mod"], ["versions:" + g("v")], ["categories:" + g("loader")]])
                    r = mr("/search?" + urllib.parse.urlencode({"query": g("q"), "facets": fc, "limit": 50, "offset": off}))
                    items = [{"id": h["project_id"], "title": h["title"], "desc": h["description"]} for h in r["hits"]]
                    total = r.get("total_hits", off + len(items))
                self.send({"items": items, "total": total, "offset": off})
            elif u.path == "/api/mods/list":
                q = urllib.parse.parse_qs(u.query)
                p = os.path.join(instdir(q["loader"][0], q["v"][0]), "mods")
                self.send(sorted(os.listdir(p)) if os.path.isdir(p) else [])
            elif u.path == "/api/ping":
                try:
                    self.send(ping(urllib.parse.parse_qs(u.query)["addr"][0]))
                except Exception:
                    self.send({"online": 0})
            elif u.path == "/guia":
                self.send(GUIDE.encode(), "text/html")
            elif u.path == "/api/export":
                q = urllib.parse.parse_qs(u.query)
                zp = export_zip(q["loader"][0], q["v"][0])
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", 'attachment; filename="%s-%s-mods.zip"' % (q["loader"][0], q["v"][0]))
                self.end_headers()
                with open(zp, "rb") as f:
                    shutil.copyfileobj(f, self.wfile)
            else:
                self.send(PAGE.encode(), "text/html")
        except Exception as e:
            self.send({"error": str(e)})

    def do_POST(self):
        r = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/api/login":
            threading.Thread(target=login, daemon=True).start()
        elif self.path == "/api/logout":
            CFG["acc"] = None
            save()
        elif self.path == "/api/config":
            for k in ("cf_key", "client_id", "servers", "nick", "ram", "java"):
                if k in r:
                    CFG[k] = r[k]
            save()
        elif self.path == "/api/mods/install":
            try:
                return self.send({"files": (cf_install if r.get("s") == "cf" else mod_install)(r["id"], r["v"], r["loader"], set())})
            except Exception as e:
                return self.send({"error": str(e)})
        elif self.path == "/api/phantom/backup":
            try:
                return self.send({"code": phantom_backup()})
            except Exception as e:
                return self.send({"error": str(e)})
        elif self.path == "/api/phantom/restore":
            try:
                phantom_restore(r.get("code", ""))
                return self.send({"ok": 1})
            except Exception as e:
                return self.send({"error": str(e)})
        elif self.path == "/api/phantom/wipe":
            try:
                phantom_wipe()
                return self.send({"ok": 1})
            except Exception as e:
                return self.send({"error": str(e)})
        elif self.path == "/api/mods/remove":
            p = os.path.join(instdir(r["loader"], r["v"]), "mods", os.path.basename(r["file"]))
            if os.path.isfile(p):
                os.remove(p)
        elif self.path == "/api/play":
            if S["busy"]:
                return self.send({"error": "Já está em andamento"})
            nick = re.sub(r"[^A-Za-z0-9_]", "", r.get("nick", ""))[:16] or "Steve"
            threading.Thread(target=play, args=(r["version"], r.get("loader", ""), nick,
                                                int(r.get("ram", 4)), r.get("java", ""), r.get("join", "")),
                             daemon=True).start()
        self.send({"ok": 1})


PAGE = """<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>MineWeb Launcher</title>
<style>
:root{--bg:#e9efe4;--p:#fbfdf8;--ink:#1d2a1a;--mute:#5d6c58;--line:#c9d6c1;--g:#3f9b3a;--gd:#2c7228;--r:#d33}
@media(prefers-color-scheme:dark){:root{--bg:#14190f;--p:#1d2418;--ink:#e6f0df;--mute:#93a58b;--line:#33402c;--g:#4cb347;--gd:#357f31}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:"Trebuchet MS",system-ui,sans-serif}
.w{max-width:900px;margin:0 auto;padding:16px;display:grid;gap:14px;grid-template-columns:1fr 1fr}
@media(max-width:720px){.w{grid-template-columns:1fr}}
.c{background:var(--p);border:2px solid var(--line);border-radius:6px;padding:16px}
h1{font:700 22px "Courier New",monospace;letter-spacing:1px;margin:0 0 12px}h2{font-size:14px;margin:0 0 8px;text-transform:uppercase;color:var(--mute)}
label{display:block;font-size:12px;color:var(--mute);text-transform:uppercase;margin:10px 0 4px}
input[type=text],input[type=password],select{width:100%;padding:9px;border:2px solid var(--line);border-radius:4px;background:var(--bg);color:var(--ink);font:inherit}
input[type=range]{width:100%;accent-color:var(--g)}
button{padding:9px 12px;font:700 13px "Courier New",monospace;color:#fff;background:var(--g);border:0;border-bottom:3px solid var(--gd);border-radius:4px;cursor:pointer}
button:disabled{opacity:.6;cursor:wait}button.x{background:#888;border-color:#666}
#go{width:100%;margin-top:14px;padding:15px;font-size:19px;letter-spacing:2px}
.bar{height:14px;background:var(--bg);border:2px solid var(--line);border-radius:3px;margin-top:12px;overflow:hidden}
.bar i{display:block;height:100%;width:0;background:var(--g);transition:width .2s}
#m{font:13px "Courier New",monospace;color:var(--mute);margin-top:8px;min-height:18px}.e{color:var(--r)!important}
.sv{display:flex;gap:8px;align-items:center;padding:8px;border:2px solid var(--line);border-radius:4px;margin-bottom:8px}
.sv div{flex:1;min-width:0}.sv b{display:block}.sv small{color:var(--mute);display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dot{width:10px;height:10px;border-radius:50%;background:#999}.dot.on{background:var(--g)}
.acc{display:flex;justify-content:space-between;align-items:center;gap:8px}
.code{font:700 26px "Courier New",monospace;letter-spacing:4px;margin:6px 0}
.n{font-size:11px;color:var(--mute);margin-top:10px}details{margin-top:10px;font-size:13px}.row{display:flex;gap:6px;margin-top:6px}
</style></head><body><div class="w">
<div class="c"><h1>MINEWEB</h1>
<h2>Conta</h2><div class="acc"><span id="who">Offline</span><span><button id="li">Entrar com Microsoft</button> <button id="lo" class="x" style="display:none">Sair</button></span></div>
<p class="n"><a href="/guia" target="_blank">Nunca configurou o login? veja o guia passo a passo</a></p>
<div id="lg"></div>
<div id="offl"><label>Nick (modo offline)</label><input type="text" id="nick" maxlength="16" placeholder="Steve"></div>
<label>Versão (todas as releases, Alpha a 1.21.11+)</label><select id="ver"></select>
<label><input type="checkbox" id="snap"> mostrar snapshots/antigas</label><label>Loader</label><select id="ld"><option value="vanilla">Vanilla</option><option value="fabric">Fabric</option><option value="neoforge">NeoForge</option></select>
<label>RAM: <b id="rv">4</b> GB</label><input type="range" id="ram" min="1" max="16" value="4">
<details><summary>Configurações</summary>
<label>Azure Client ID (login Microsoft)</label><input type="text" id="cid" placeholder="00000000-0000-0000-0000-000000000000">
<label>API key do CurseForge (opcional)</label><input type="text" id="cfk">
<label>Caminho do Java (vazio = automático)</label><input type="text" id="java"></details>
<button id="go">JOGAR</button><button id="exp" class="x" style="width:100%;margin-top:8px;display:none">BAIXAR .ZIP DOS MODS (para Pojav/Zalith)</button><div class="bar"><i id="f"></i></div><div id="m"></div></div>
<div class="c"><h1>SERVIDORES</h1><div id="sl"></div>
<div class="row"><input type="text" id="sn" placeholder="Nome"><input type="text" id="sa" placeholder="ip:porta"><button id="sadd">+</button></div>
<p class="n">Servidores online exigem conta Microsoft. Login offline só funciona em servers offline/LAN. O botão Entrar abre o jogo já conectado (1.20+ direto; versões antigas também).</p></div>
<div class="c" style="grid-column:1/-1"><h1>MODS</h1><div class="row"><select id="msrc" style="width:auto"><option value="mr">Modrinth</option><option value="cf">CurseForge</option></select><input type="text" id="mq" placeholder="Buscar mods..."><button id="ms">Buscar</button></div><div id="mr" style="margin-top:8px"></div><h2 style="margin-top:12px">Instalados</h2><div id="mi"></div><p class="n" id="mn"></p></div>
<div class="c" style="grid-column:1/-1"><h1>MODO PHANTOM</h1>
<p class="n">Guarda os mods baixados num arquivo com um código de 5 caracteres, que você usa depois para trazê-los de volta, e depois apaga tudo que foi baixado (jars, libs, assets, Java, mods) para liberar espaço. A conta, os servidores salvos e os códigos continuam guardados.</p>
<div class="row"><button id="pbk">Salvar mods e gerar código</button><span id="pcode" class="code"></span></div>
<div class="row"><input type="text" id="prc" maxlength="5" placeholder="CÓDIGO" style="text-transform:uppercase;max-width:140px"><button id="prs">Restaurar código</button></div>
<div class="row"><button id="pwipe" class="x">Apagar todos os arquivos baixados</button></div>
<div id="pm" class="n"></div></div>
</div><script>
var $=function(i){return document.getElementById(i)},V=[],SV=[],acc=null,AND=false;
function api(p,b){return fetch(p,b===undefined?{}:{method:"POST",body:JSON.stringify(b)}).then(function(r){return r.json()})}
function cfg(){var b={nick:$("nick").value,ram:+$("ram").value,java:$("java").value,servers:SV};
if($("cid").value.trim())b.client_id=$("cid").value.trim();if($("cfk").value.trim())b.cf_key=$("cfk").value.trim();
api("/api/config",b)}
function fill(keep){var s=$("snap").checked,o="";V.forEach(function(x){if(s||x.type=="release")o+="<option>"+x.id+"</option>"});$("ver").innerHTML=o;if(keep)$("ver").value=keep}
function sv(){var h="";SV.forEach(function(s,i){h+='<div class="sv"><span class="dot" id="d'+i+'"></span><div><b>'+esc(s.name)+'</b><small id="i'+i+'">'+esc(s.addr)+'</small></div><button onclick="play(\\''+i+'\\')">Entrar</button><button class="x" onclick="del('+i+')">x</button></div>'});$("sl").innerHTML=h;
SV.forEach(function(s,i){api("/api/ping?addr="+encodeURIComponent(s.addr)).then(function(p){if(p.online){$("d"+i).className="dot on";$("i"+i).textContent=p.motd+" | "+p.players+"/"+p.max+" | "+p.ver+" | "+p.ms+"ms"}else $("i"+i).textContent=s.addr+" (offline)"})})}
function esc(t){return String(t).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function del(i){SV.splice(i,1);cfg();sv()}
$("sadd").onclick=function(){if(!$("sa").value)return;SV.push({name:$("sn").value||$("sa").value,addr:$("sa").value.trim()});$("sn").value=$("sa").value="";cfg();sv()};
function play(i){cfg();api("/api/play",{nick:$("nick").value,version:$("ver").value,loader:$("ld").value,ram:+$("ram").value,java:$("java").value,join:i===undefined?"":SV[i].addr}).then(poll)}
$("go").onclick=function(){play()};$("snap").onchange=function(){fill($("ver").value)};
$("ram").oninput=function(){$("rv").textContent=this.value};
$("li").onclick=function(){cfg();api("/api/login",{}).then(poll)};$("lo").onclick=function(){api("/api/logout",{}).then(poll)};
function poll(){api("/api/status").then(function(r){var s=r.s,l=r.l;acc=r.acc;
$("who").textContent=acc?"Conta: "+acc:"Offline";$("li").style.display=acc?"none":"";$("lo").style.display=acc?"":"none";$("offl").style.display=acc?"none":"";
$("lg").innerHTML=l.state=="wait"?'Abra <a href="'+l.url+'" target="_blank">'+l.url+'</a> e digite:<div class="code">'+l.code+'</div>':(l.state=="err"?'<div class="e">'+esc(l.err)+'</div>':"");
$("f").style.width=s.pct+"%";$("m").className=s.err?"e":"";$("m").textContent=s.err||s.msg;$("go").disabled=s.busy;$("go").textContent=s.busy?"AGUARDE...":"JOGAR";
if(s.busy||l.state=="wait")setTimeout(poll,1000)})}
api("/api/state").then(function(s){AND=!!s.android;$("cfk").value=s.cf_key||"";$("nick").value=s.nick;$("ram").value=s.ram;$("rv").textContent=s.ram;$("java").value=s.java;$("cid").value=s.client_id;SV=s.servers;sv();
if(AND){$("go").style.display="none";$("exp").style.display=""}
api("/api/versions").then(function(v){if(v.error){$("m").className="e";$("m").textContent=v.error;return}V=v;fill();mods()})});
$("exp").onclick=function(){if($("ld").value=="vanilla"){alert("Escolha Fabric ou NeoForge: a versão vanilla não tem mods para exportar.");return}
location.href="/api/export?v="+encodeURIComponent($("ver").value)+"&loader="+$("ld").value};
$("pbk").onclick=function(){$("pm").textContent="Guardando...";api("/api/phantom/backup",{}).then(function(r){if(r.error){$("pm").className="e";$("pm").textContent=r.error;$("pcode").textContent=""}else{$("pm").className="";$("pm").textContent="Guarde este código, ele é a única forma de recuperar os mods depois.";$("pcode").textContent=r.code}})};
$("prs").onclick=function(){$("pm").textContent="Restaurando...";api("/api/phantom/restore",{code:$("prc").value}).then(function(r){$("pm").className=r.error?"e":"";$("pm").textContent=r.error||"Mods restaurados.";if(!r.error)mods()})};
$("pwipe").onclick=function(){if(!confirm("Isso apaga todos os jars, bibliotecas, assets, Java e mods baixados. A conta, os servidores e os códigos salvos continuam. Continuar?"))return;
$("pm").textContent="Apagando...";api("/api/phantom/wipe",{}).then(function(r){$("pm").className=r.error?"e":"";$("pm").textContent=r.error||"Tudo apagado. Clique em JOGAR para baixar de novo.";mods()})};
function mq(){return "v="+encodeURIComponent($("ver").value)+"&loader="+$("ld").value}
function mods(){if($("ld").value=="vanilla"){$("mn").textContent="Escolha Fabric ou NeoForge para usar mods.";$("mi").innerHTML="";return}
$("mn").textContent="Mods para "+$("ver").value+" ("+$("ld").value+"). Cada versão/loader tem sua própria pasta de jogo e saves."+(AND?" Android: copie a pasta mods de /storage/emulated/0/MineWeb/instances/ para o Pojav/Zalith.":"");
api("/api/mods/list?"+mq()).then(function(l){var h="";l.forEach(function(f){h+='<div class="sv"><div><b>'+esc(f)+'</b></div><button class="x" data-f="'+esc(f)+'" onclick="rm(this.dataset.f)">remover</button></div>'});$("mi").innerHTML=h||"<small>Nenhum mod instalado.</small>"})}
function rm(f){api("/api/mods/remove",{v:$("ver").value,loader:$("ld").value,file:f}).then(mods)}
var MR=[],MTOT=0;
function rowmod(m,i){return '<div class="sv"><div><b>'+esc(m.title)+'</b><small>'+esc(m.desc)+'</small></div><button data-i="'+i+'" onclick="inst(this)">Instalar</button></div>'}
function msearch(append){if($("ld").value=="vanilla"){mods();return}
var off=append?MR.length:0;if(!append){MR=[];MTOT=0;$("mr").innerHTML="Buscando..."}
api("/api/mods/search?q="+encodeURIComponent($("mq").value)+"&s="+$("msrc").value+"&offset="+off+"&"+mq()).then(function(r){
if(r.error){$("mr").innerHTML='<div class="e">'+esc(r.error)+'</div>';return}
MTOT=r.total;var start=MR.length;MR=MR.concat(r.items);
var h=append?$("mr").innerHTML.replace(/<button id="mmore".*$/,""):"";
MR.forEach(function(m,i){if(i>=start||!append)h+=rowmod(m,i)});
if(!MR.length)h="Nada encontrado para essa busca.";
if(MR.length<MTOT)h+='<button id="mmore" style="width:100%;margin-top:8px" onclick="msearch(true)">Carregar mais ('+MR.length+' de '+MTOT+')</button>';
else if(MR.length)h+='<p class="n">'+MR.length+' de '+MTOT+' resultados, mostrando todos.</p>';
$("mr").innerHTML=h})};
$("ms").onclick=function(){msearch(false)};
$("mq").onkeydown=function(e){if(e.key=="Enter")msearch(false)};
function inst(b){var m=MR[+b.dataset.i];b.disabled=true;b.textContent="...";api("/api/mods/install",{id:m.id,s:$("msrc").value,v:$("ver").value,loader:$("ld").value}).then(function(r){b.textContent=r.error?"erro":"ok";if(r.error)alert(r.error);mods()})}
function modctxchange(){MR=[];MTOT=0;$("mr").innerHTML="";mods()}
$("ld").onchange=modctxchange;$("ver").onchange=modctxchange;
poll();
</script></body></html>"""

GUIDE = """<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Guia de login — MineWeb</title>
<style>
:root{--bg:#e9efe4;--p:#fbfdf8;--ink:#1d2a1a;--mute:#5d6c58;--line:#c9d6c1;--g:#3f9b3a;--gd:#2c7228;--r:#d33}
@media(prefers-color-scheme:dark){:root{--bg:#14190f;--p:#1d2418;--ink:#e6f0df;--mute:#93a58b;--line:#33402c;--g:#4cb347;--gd:#357f31}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:"Trebuchet MS",system-ui,sans-serif}
.w{max-width:640px;margin:0 auto;padding:20px}
h1{font:700 22px "Courier New",monospace;letter-spacing:1px}
.step{background:var(--p);border:2px solid var(--line);border-radius:6px;padding:16px;margin-bottom:14px;position:relative}
.step b.n{position:absolute;top:-12px;left:14px;background:var(--g);color:#fff;border-radius:50%;width:26px;height:26px;display:flex;align-items:center;justify-content:center;font:700 14px "Courier New",monospace}
.step h3{margin:4px 0 8px}
.step p{margin:6px 0;font-size:14px;line-height:1.5}
.step code{background:var(--bg);border:1px solid var(--line);border-radius:3px;padding:2px 5px;font-size:13px}
a{color:var(--g)}
input[type=text]{width:100%;padding:9px;border:2px solid var(--line);border-radius:4px;background:var(--bg);color:var(--ink);font:inherit;margin-top:8px}
button{padding:10px 14px;font:700 13px "Courier New",monospace;color:#fff;background:var(--g);border:0;border-bottom:3px solid var(--gd);border-radius:4px;cursor:pointer;margin-top:8px}
.warn{background:#5a3b1a22;border-left:4px solid #c98b2e;padding:10px;font-size:13px;margin-top:10px}
.ok{color:var(--g)}.e{color:var(--r)}
img{max-width:100%;border:2px solid var(--line);border-radius:4px;margin-top:8px}
</style></head><body><div class="w">
<h1>COMO CONFIGURAR O LOGIN MICROSOFT</h1>
<p>Isso é necessário só para jogar em servidores online, que conferem se você tem uma conta Minecraft de verdade. Leva uns 5 minutos e só precisa ser feito uma vez.</p>

<div class="step"><b class="n">1</b><h3>Entre no portal do Azure</h3>
<p>Acesse <a href="https://portal.azure.com" target="_blank">portal.azure.com</a>. Use uma conta Microsoft pessoal (a mesma do Minecraft ou outra, tanto faz, não precisa ser a mesma), nunca uma conta escolar ou de trabalho.</p>
<div class="warn">Se o navegador entrar sozinho com seu e-mail escolar: abra uma <b>janela anônima/privada</b> (Ctrl+Shift+N no Chrome, Ctrl+Shift+P no Firefox) e acesse o link de novo por ali, para não puxar a sessão salva da escola. Se mesmo assim ele entrar pela conta escolar, clique no ícone da conta no canto superior direito do Azure e escolha "Usar outra conta". Algumas escolas bloqueiam a criação de registros de aplicativo nas contas institucionais; nesse caso não tem jeito pelo lado do Azure, é só usar a conta pessoal mesmo.</div></div>

<div class="step"><b class="n">2</b><h3>Crie um registro de aplicativo</h3>
<p>Na busca do topo, digite <code>Registros de aplicativo</code> (App registrations) e abra. Clique em <code>+ Novo registro</code>.</p></div>

<div class="step"><b class="n">3</b><h3>Preencha o registro</h3>
<p>Nome: qualquer um, por exemplo <code>MineWeb</code>.</p>
<p>Em <b>Tipos de conta com suporte</b>, marque a opção <code>Contas pessoais da Microsoft</code> (consumers) — não a opção de conta organizacional/empresa.</p>
<p>Em <b>URI de redirecionamento</b>, escolha a plataforma <code>Cliente público/nativo (para dispositivos móveis e desktop)</code> e cole:</p>
<p><code>https://login.microsoftonline.com/common/oauth2/nativeclient</code></p>
<p>Clique em <b>Registrar</b>.</p></div>

<div class="step"><b class="n">4</b><h3>Copie o Client ID</h3>
<p>Na página que abrir (Visão Geral), copie o valor de <b>ID do aplicativo (cliente)</b>. É um código parecido com <code>a1b2c3d4-...</code>.</p></div>

<div class="step"><b class="n">5</b><h3>Ative o fluxo de dispositivo</h3>
<p>No menu da esquerda, clique em <b>Autenticação</b>. Desça até <b>Configurações avançadas</b> e marque <b>Sim</b> em <code>Permitir fluxos de cliente público</code>. Clique em <b>Salvar</b> no topo.</p></div>

<div class="step"><b class="n">6</b><h3>Cole o Client ID aqui</h3>
<p>Cole o código que você copiou no passo 4:</p>
<input type="text" id="cid" placeholder="00000000-0000-0000-0000-000000000000">
<button id="save">Salvar</button> <span id="sm"></span>
</div>

<div class="step"><b class="n">7</b><h3>Peça aprovação da Mojang (opcional, mas recomendado)</h3>
<p>Sem isso o login às vezes falha com o erro <code>unauthorized_client</code>. Preencha o formulário em <a href="https://aka.ms/mce-reviewappid" target="_blank">aka.ms/mce-reviewappid</a> com o mesmo Client ID. A aprovação costuma demorar alguns dias.</p>
<div class="warn">Enquanto não for aprovado, você ainda consegue testar o login: ele só falha com esse erro específico em alguns casos.</div></div>

<p><a href="/">&larr; Voltar para o launcher</a></p>
</div><script>
var $=function(i){return document.getElementById(i)};
fetch("/api/state").then(function(r){return r.json()}).then(function(s){$("cid").value=s.client_id||""});
$("save").onclick=function(){
  fetch("/api/config",{method:"POST",body:JSON.stringify({client_id:$("cid").value.trim()})})
    .then(function(r){return r.json()}).then(function(){$("sm").className="ok";$("sm").textContent="Salvo! Volte ao launcher e clique em Entrar com Microsoft."});
};
</script></body></html>"""

if __name__ == "__main__":
    os.makedirs(ROOT, exist_ok=True)
    try:
        CFG.update(json.load(open(CF)))
    except Exception:
        pass
    print("MineWeb Launcher em http://127.0.0.1:%d  (Ctrl+C para sair)" % PORT)
    threading.Timer(1, lambda: webbrowser.open("http://127.0.0.1:%d" % PORT)).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
