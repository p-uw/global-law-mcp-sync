import os
import re
import json
import urllib.request
import subprocess

REPO_DIR = "./global-law"
SQL_FILE = "batch_insert.sql"
MAX_ROWS_PER_RUN = 40000  # D1無料枠(10万行書き込み/日)に収める安全上限
BATCH_SIZE = 2000

def escape_sql(val):
    if val is None:
        return "NULL"
    return "'" + str(val).replace("'", "''") + "'"

def parse_gitmodules(gitmodules_path):
    """親リポジトリの .gitmodules から全710+の法域とGitHubリポジトリURLを抽出する"""
    corpora = []
    if not os.path.exists(gitmodules_path):
        return corpora
    with open(gitmodules_path, "r", encoding="utf-8") as f:
        content = f.read()

    blocks = content.split("[submodule ")
    for b in blocks[1:]:
        path_m = re.search(r'path\s*=\s*(.+)', b)
        url_m = re.search(r'url\s*=\s*(.+)', b)
        if path_m and url_m:
            sub_path = path_m.group(1).strip()
            repo_url = url_m.group(1).strip().removesuffix(".git")
            # https://github.com/lexifina/japan-law -> lexifina/japan-law
            parts = repo_url.split("/")
            if len(parts) >= 2:
                owner_repo = f"{parts[-2]}/{parts[-1]}"
                country_slug = sub_path.split("/")[0]
                corpora.append({
                    "country_code": country_slug,
                    "sub_path": sub_path,
                    "owner_repo": owner_repo,
                    "repo_name": parts[-1]
                })
    return corpora

def fetch_repo_laws(corpus):
    """GitHub Trees API を使って各リポジトリ内の全法令ファイル(.md)一覧を一括取得する"""
    owner_repo = corpus["owner_repo"]
    api_url = "https://api." + "github.com" + f"/repos/{owner_repo}/git/trees/HEAD?recursive=1"
    req = urllib.request.Request(api_url, headers={"User-Agent": "global-law-d1-sync"})
    github_token = os.environ.get("GITHUB_TOKEN")
    if github_token:
        req.add_header("Authorization", f"Bearer {github_token}")

    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            data = json.loads(res.read().decode("utf-8"))
    except Exception as e:
        print(f"Skip {owner_repo}: {e}")
        return

    for item in data.get("tree", []):
        if item.get("type") != "blob":
            continue
        fpath = item.get("path", "")
        # ドキュメント類を除き、法令データ(.md)のみ対象にする
        if not fpath.endswith(".md") or fpath in ("README.md", "README.en.md", "REPRODUCE.md", "LICENSE.md", "SOURCES.md"):
            continue

        # ファイルパスから法令タイトル・番号の仮タイトルを生成
        stem = os.path.splitext(os.path.basename(fpath))[0]
        parent = os.path.dirname(fpath)
        title = f"{corpus['sub_path']}: {parent}/{stem}" if parent else f"{corpus['sub_path']}: {stem}"

        yield {
            "country_code": corpus["country_code"],
            "law_number": stem,
            "title": title,
            "category": corpus["sub_path"],
            "repo_name": corpus["repo_name"],
            "file_path": fpath,
            "effective_date": None
        }

def main():
    corpora = parse_gitmodules(os.path.join(REPO_DIR, ".gitmodules"))
    print(f"Found {len(corpora)} corpora in .gitmodules")

    # 毎回同じ国から処理しないよう、日付ベースで開始位置をローテーションする
    import datetime
    day_offset = datetime.date.today().toordinal() % max(len(corpora), 1)
    rotated_corpora = corpora[day_offset:] + corpora[:day_offset]

    count = 0
    batch = []

    with open(SQL_FILE, "w", encoding="utf-8") as out:
        for corpus in rotated_corpora:
            for rec in fetch_repo_laws(corpus):
                row = (
                    f"({escape_sql(rec['country_code'])}, "
                    f"{escape_sql(rec['law_number'])}, "
                    f"{escape_sql(rec['title'])}, "
                    f"{escape_sql(rec['category'])}, "
                    f"{escape_sql(rec['repo_name'])}, "
                    f"{escape_sql(rec['file_path'])}, "
                    f"{escape_sql(rec['effective_date'])})"
                )
                batch.append(row)
                count += 1

                if len(batch) >= BATCH_SIZE:
                    out.write(
                        "INSERT OR IGNORE INTO laws "
                        "(country_code, law_number, title, category, repo_name, file_path, effective_date) VALUES\n"
                        + ",\n".join(batch) + ";\n"
                    )
                    batch = []

                if count >= MAX_ROWS_PER_RUN:
                    break
            if count >= MAX_ROWS_PER_RUN:
                break

        if batch:
            out.write(
                "INSERT OR IGNORE INTO laws "
                "(country_code, law_number, title, category, repo_name, file_path, effective_date) VALUES\n"
                + ",\n".join(batch) + ";\n"
            )

    print(f"Generated {count} individual law rows.")
    if count > 0:
        subprocess.run(
            ["npx", "wrangler", "d1", "execute", "global-law-index", "--remote", f"--file={SQL_FILE}"],
            check=True
        )

if __name__ == "__main__":
    main()
