"""Run the website on this computer to look at it:  python run_local.py   (then open http://127.0.0.1:8100)

Settings come from dev.env next to this file when it's there (KEY=value lines; a relative SITE_DB is relative to
this folder). Values already set in the environment win. For a real server, see README.md.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load_env(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = (x.strip() for x in line.split("=", 1))
            if key == "SITE_DB" and value and not os.path.isabs(value):
                value = os.path.join(HERE, value)
            os.environ.setdefault(key, value)


if __name__ == "__main__":
    load_env(os.path.join(HERE, "dev.env"))
    sys.path.insert(0, HERE)
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8100")), app_dir=HERE)
