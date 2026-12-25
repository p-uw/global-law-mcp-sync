import os
import json
import glob
import subprocess

REPO_DIR = "./global-law"
SQL_FILE = "batch_insert.sql"
MAX_ROWS_PER_RUN = 40000  # 1日の無料枠(10万行書き込み)に収める安全値
BATCH_SIZE = 2000

def escape_sql(val):
    if val is None:
        return "NULL"
    return "'" + str(val).replace("'", "''") + "'"

def main():
    count = 0
    batch = []
    
    with open(SQL_FILE, "w", encoding="utf-8") as out:
        index_files = glob.glob(os.path.join(REPO_DIR, "**", "*.json*"), recursive=True)
        for file_path in index_files:
            if ".git" in file_path:
                continue
            with open(file_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                        country = (item.get("country") or item.get("jurisdiction") or "unknown").lower()
                        title = item.get("title") or item.get("name")
                        path = item.get("path") or item.get("file_path")
                        if not title or not path:
                            continue
                        
                        row = (
                            f"({escape_sql(country)}, "
                            f"{escape_sql(item.get('number') or item.get('citation'))}, "
                            f"{escape_sql(title)}, "
                            f"{escape_sql(item.get('type') or item.get('category'))}, "
                            f"{escape_sql(f'{country}-law')}, "
                            f"{escape_sql(path)}, "
                            f"{escape_sql(item.get('date') or item.get('effective_date'))})"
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
                    except json.JSONDecodeError:
                        continue
            if count >= MAX_ROWS_PER_RUN:
                break

        if batch:
            out.write(
                "INSERT OR IGNORE INTO laws "
                "(country_code, law_number, title, category, repo_name, file_path, effective_date) VALUES\n"
                + ",\n".join(batch) + ";\n"
            )

    print(f"Generated {count} rows. Executing wrangler...")
    if count > 0:
        subprocess.run(
            ["npx", "wrangler", "d1", "execute", "global-law-index", "--remote", f"--file={SQL_FILE}"],
            check=True
        )

if __name__ == "__main__":
    main()
