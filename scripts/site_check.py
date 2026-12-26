# -*- coding: utf-8 -*-
"""三個 GitHub Pages 網站的發布前檢查（只用標準函式庫；本機 pre-push hook 與 GitHub Actions 共用）。

用法：
  python site_check.py <repo路徑>            檢查；有錯誤時結束碼 1（pre-push 會擋下 push）
  python site_check.py <repo路徑> --fix      先依頁面自動重產 sitemap（勞工、計時器），再檢查
  python site_check.py <repo路徑> --local    另做跨 repo 檢查（三站 errlog.js、site_check.py 副本是否一致）

正本：D:\\Claude\\site_tools\\site_check.py；各 repo 的 scripts/site_check.py 是副本（給 GitHub Actions 用），
改正本後執行 python D:\\Claude\\site_tools\\sync_tools.py 同步到三個 repo。

檢查項目（錯誤＝擋下；警告＝提醒）：
  每頁：errlog.js、GoatCounter 統計碼（代號正確）、canonical（網址與檔案位置一致）、<title>
  本機資源：src/href 指到的檔案存在；同一檔案在各頁的 ?v= 版本一致
  sitemap：sitemap-pages.xml 的網址＝所有頁面（不多不少）；sitemap.xml 已停用（2026-11-29），出現就報錯
  勞工：各頁導覽列一致、首頁連到每個頁面
  計時器：中英文 HTML 中可切換語言的區塊數量一致（依 app.js 的 TEXTS）
  年份：<title> 裡的年份早於今年 → 錯誤（每年 1 月提醒改年份）
"""
import os, re, sys, json, subprocess, datetime, hashlib
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

ORIGIN = "https://chengcheming-ai.github.io"
SITES = {
    "labor-calculator":  {"goat": "laborcalc-tw",      "gen_sitemap": True,  "nav": True, "home_links_all": True},
    "interval-timer":    {"goat": "intervaltimer-tw",  "gen_sitemap": True,  "i18n": ("index.html", "en/index.html")},
    "wedding-look":      {"base": "https://weddinglook.pages.dev/", "goat": "weddinglook-tw",    "gen_sitemap": True, "private": ("paid", "server", "tools")},  # 付費內容與提示詞不可公開
    "zhu-zai-shen-pang": {"goat": "zhuzaishenpang-tw", "gen_sitemap": False},  # 由 scripts/build-song-pages.js 產生
}
SKIP_DIRS = {"node_modules", "scripts", "audio", "paid", "server", "tools"}
THIS_YEAR = datetime.date.today().year


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.children = tag, dict(attrs), parent, []
        self.classes = set((self.attrs.get("class") or "").split())


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class Doc(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", [], None); self.cur = self.root
        self.title = ""; self._in_title = False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs, self.cur); self.cur.children.append(n)
        if tag == "title": self._in_title = True
        if tag not in VOID: self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, attrs, self.cur))

    def handle_endtag(self, tag):
        if tag == "title": self._in_title = False
        n = self.cur
        while n is not self.root and n.tag != tag: n = n.parent
        if n is not self.root: self.cur = n.parent

    def handle_data(self, data):
        if self._in_title: self.title += data

    def all(self):
        stack = [self.root]
        while stack:
            n = stack.pop(); yield n; stack.extend(reversed(n.children))

    # 只支援本專案用到的選擇器：tag、.class、tag.class、子代「>」、後代「空白」
    def select(self, selector):
        out = []
        for part in selector.split(","):
            steps = re.findall(r">|[^\s>]+", part.strip())
            out += [n for n in self.all() if _match(n, steps)]
        return out


def _simple(n, s):
    m = re.fullmatch(r"([a-z0-9]*)((?:\.[\w-]+)*)", s)
    if not m: return False
    tag, cls = m.group(1), [c for c in m.group(2).split(".") if c]
    return (not tag or n.tag == tag) and all(c in n.classes for c in cls)


def _match(n, steps):
    if not steps or not _simple(n, steps[-1]): return False
    rest = steps[:-1]
    if not rest: return True
    if rest[-1] == ">":
        return n.parent is not None and _match(n.parent, rest[:-1])
    p = n.parent
    while p is not None:
        if _match(p, rest): return True
        p = p.parent
    return False


def git_date(repo, rel):
    try:
        if subprocess.run(["git", "-C", repo, "status", "--porcelain", "--", rel], capture_output=True, text=True).stdout.strip():
            return datetime.date.today().isoformat()
        d = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%cs", "--", rel], capture_output=True, text=True).stdout.strip()
        return d or datetime.date.today().isoformat()
    except Exception:
        return datetime.date.today().isoformat()


def pages_of(repo):
    out = []
    for dp, dns, fns in os.walk(repo):
        dns[:] = [d for d in dns if not d.startswith(".") and d not in SKIP_DIRS]
        for f in fns:
            if f.endswith(".html") and f != "404.html":
                out.append(os.path.relpath(os.path.join(dp, f), repo).replace("\\", "/"))
    return sorted(out, key=lambda p: (p.count("/"), p))


def url_of(base, rel):
    return base + (rel[:-len("index.html")] if rel.endswith("index.html") else rel)


def sitemap_urls(path):
    if not os.path.exists(path): return None
    return re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", open(path, encoding="utf-8").read())


def write_sitemaps(repo, base, pages):
    rows = [f"  <url><loc>{url_of(base, p)}</loc><lastmod>{git_date(repo, p)}</lastmod></url>" for p in pages]
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(rows) + "\n</urlset>\n"
    with open(os.path.join(repo, "sitemap-pages.xml"), "w", encoding="utf-8", newline="\n") as fh: fh.write(xml)
    print(f"已重產 sitemap：{len(pages)} 個網址")


def check(repo, fix=False):
    errors, warns = [], []
    repo = os.path.abspath(repo)
    idx = os.path.join(repo, "index.html")
    if not os.path.exists(idx): return [f"找不到 {idx}"], []
    canon = next((n.attrs.get("href", "") for n in Doc(open(idx, encoding="utf-8").read()).all()
                  if n.tag == "link" and n.attrs.get("rel") == "canonical"), "")
    key = next((k for k, c in SITES.items() if c.get("base") and canon.startswith(c["base"])), urlparse(canon).path.strip("/").split("/")[0])
    if key not in SITES: return [f"無法從首頁 canonical 判斷是哪個網站：{canon!r}"], []
    cfg, base = SITES[key], SITES[key].get("base") or f"{ORIGIN}/{key}/"
    pages = pages_of(repo)
    if fix and cfg["gen_sitemap"]: write_sitemaps(repo, base, pages)

    docs, versions, navs = {}, {}, {}
    for rel in pages:
        text = open(os.path.join(repo, rel), encoding="utf-8").read()
        d = docs[rel] = Doc(text)
        nodes = list(d.all())
        scripts = [n for n in nodes if n.tag == "script"]
        if not any("errlog.js" in (s.attrs.get("src") or "") for s in scripts): errors.append(f"{rel}：缺少 errlog.js")
        gc = [s.attrs.get("data-goatcounter", "") for s in scripts if s.attrs.get("data-goatcounter")]
        if not gc: errors.append(f"{rel}：缺少 GoatCounter 統計碼")
        elif not all(f"//{cfg['goat']}.goatcounter.com" in g for g in gc): errors.append(f"{rel}：GoatCounter 代號不是 {cfg['goat']}")
        can = [n.attrs.get("href", "") for n in nodes if n.tag == "link" and n.attrs.get("rel") == "canonical"]
        if not can: errors.append(f"{rel}：缺少 canonical")
        elif can[0] != url_of(base, rel): errors.append(f"{rel}：canonical 是 {can[0]}，應為 {url_of(base, rel)}")
        title = d.title.strip()
        if not title: errors.append(f"{rel}：缺少 <title>")
        for y in re.findall(r"(?<!\d)(20\d\d)(?!\d)", title):
            if int(y) < THIS_YEAR: errors.append(f"{rel}：標題年份 {y} 已過期（今年 {THIS_YEAR}），標題與頁內速查表都要更新")
        # 本機資源存在、?v= 一致
        for n in nodes:
            for attr in ("src", "href"):
                v = n.attrs.get(attr)
                if not v or n.tag == "a" and attr == "href" and v.startswith("#"): continue
                if re.match(r"^(https?:|//|#|mailto:|tel:|data:|javascript:)", v): continue
                pu = urlparse(v); target = os.path.normpath(os.path.join(os.path.dirname(os.path.join(repo, rel)), pu.path))
                if pu.path.endswith("/") or pu.path in ("", "."):
                    target = os.path.join(target, "index.html")
                if not os.path.exists(target):
                    errors.append(f"{rel}：{attr}=\"{v}\" 指到的檔案不存在")
                if re.search(r"\.(css|js|png|svg|jpg|webp|ico|webmanifest)$", pu.path):
                    m = re.search(r"(?:^|&)v=([^&]+)", pu.query)
                    versions.setdefault(os.path.relpath(target, repo).replace("\\", "/"), {}).setdefault(m.group(1) if m else "(無)", []).append(rel)
        nav = next((n for n in nodes if n.tag == "nav"), None)
        if nav is not None:
            navs[rel] = {urljoin(url_of(base, rel), a.attrs.get("href", "")).split("#")[0]
                         for a in Doc_walk(nav) if a.tag == "a" and a.attrs.get("href")}

    for res, vs in versions.items():
        if len(vs) > 1:
            errors.append(f"{res} 的 ?v= 版本不一致：" + "；".join(f"v={k} 在 {', '.join(p[:3])}{'…' if len(p) > 3 else ''}" for k, p in vs.items()))

    # sitemap 涵蓋
    want = {url_of(base, p) for p in pages}
    if os.path.exists(os.path.join(repo, "sitemap.xml")):
        errors.append("sitemap.xml 已停用（只保留 sitemap-pages.xml，根目錄索引與 GSC 都指向它），請刪除")
    for f in ("sitemap-pages.xml",):
        got = sitemap_urls(os.path.join(repo, f))
        if got is None: errors.append(f"缺少 {f}"); continue
        miss, extra = want - set(got), set(got) - want
        if miss: errors.append(f"{f} 缺少：" + ", ".join(sorted(miss)) + ("（執行 --fix 自動重產）" if cfg["gen_sitemap"] else "（重跑 node scripts/build-song-pages.js）"))
        if extra: errors.append(f"{f} 多出不存在的頁面：" + ", ".join(sorted(extra)))

    if cfg.get("nav") and navs:
        ref = navs.get("index.html") or next(iter(navs.values()))
        for rel, s in navs.items():
            if s != ref:
                errors.append(f"{rel}：導覽列和首頁不同（少 {sorted(ref - s)}，多 {sorted(s - ref)}）")
    if cfg.get("home_links_all"):
        links = {urljoin(base, a.attrs.get("href", "")).split("#")[0] for a in docs["index.html"].all() if a.tag == "a"}
        for p in pages:
            if p != "index.html" and url_of(base, p) not in links:
                errors.append(f"首頁沒有連到 {p}（新增頁面要加首頁卡片）")
    if cfg.get("private"):
        r = subprocess.run(["git", "-C", repo, "ls-files", "--", *cfg["private"]], capture_output=True, text=True, encoding="utf-8")
        if r.stdout.strip(): errors.append("不可公開的檔案進了 git：" + "、".join(r.stdout.split("\n")[:3]))
    if cfg.get("i18n"):
        zh, en = cfg["i18n"]
        appjs = os.path.join(repo, "app.js")
        m = re.search(r"const TEXTS\s*=\s*'([^']+)'", open(appjs, encoding="utf-8").read()) if os.path.exists(appjs) else None
        if not m: warns.append("app.js 找不到 TEXTS，略過中英結構檢查")
        else:
            for sel in m.group(1).split(","):
                a, b = len(docs[zh].select(sel)), len(docs[en].select(sel))
                if a != b: errors.append(f"中英文 HTML 結構不一致：「{sel.strip()}」中文 {a} 個、英文 {b} 個（切換語言會錯位）")
    return errors, warns


def Doc_walk(node):
    stack = [node]
    while stack:
        n = stack.pop(); yield n; stack.extend(n.children)


def local_checks(repo):
    """跨 repo：三站 errlog.js 一致、site_check.py 副本與正本一致"""
    errors = []
    own = os.path.join(repo, "tools", "check.js")  # 喜酒穿搭：選項、照片、提示詞數量是否對得上（只在本機）
    if os.path.exists(own):
        r = subprocess.run(["node", own], capture_output=True, text=True, encoding="utf-8")
        if r.returncode: errors.append("tools/check.js 沒通過：" + ((r.stdout or "") + (r.stderr or "")).strip()[-400:])
    cfg_f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "repos.json")
    if not os.path.exists(cfg_f): return errors
    repos = json.load(open(cfg_f, encoding="utf-8"))
    # 忽略換行符號差異：git autocrlf 在 pull/rebase 後會把檔案轉成 CRLF，內容其實相同（2026-12-05 曾誤擋 push）
    h = lambda p: hashlib.md5(open(p, "rb").read().replace(b"\r\n", b"\n")).hexdigest() if os.path.exists(p) else None
    errs = {r: h(os.path.join(r, "errlog.js")) for r in repos}
    if len(set(errs.values())) > 1:
        errors.append("三站 errlog.js 內容不同步：" + "；".join(f"{os.path.basename(r)}={v and v[:7]}" for r, v in errs.items()))
    master = h(os.path.abspath(__file__))
    for r in repos:
        if h(os.path.join(r, "scripts", "site_check.py")) != master:
            errors.append(f"{os.path.basename(r)} 的 scripts/site_check.py 不是最新版（執行 python D:/Claude/site_tools/sync_tools.py）")
    return errors


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    repo = args[0] if args else "."
    errors, warns = check(repo, fix="--fix" in sys.argv)
    if "--local" in sys.argv: errors += local_checks(repo)
    name = os.path.basename(os.path.abspath(repo))
    for w in warns: print(f"⚠️ {w}")
    if errors:
        print(f"❌ {name}：{len(errors)} 個問題（push 已擋下；修正後再 push，緊急時可用 git push --no-verify）")
        for e in errors: print("  - " + e)
        sys.exit(1)
    print(f"✅ {name}：網站檢查通過")
