import sys

import uvicorn

import config as c

if __name__ == "__main__":
    public = sys.argv[1] == "gateway"
    uvicorn.run(
        "gateway:app" if public else "app:app",
        host="127.0.0.2" if public else "127.0.0.1",
        port=c.public if public else c.admin,
        fd=int(sys.argv[2]) if public and len(sys.argv) == 3 else None,
        proxy_headers=False,
        access_log=False,
        limit_concurrency=40,
        ws="none",
        log_level="critical",
    )
