"""대시보드 실행: python run.py  (포트 변경: LPMON_PORT=8080 python run.py)"""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("lpmon.web:app", host=os.environ.get("LPMON_HOST", "0.0.0.0"),
                port=int(os.environ.get("LPMON_PORT", "8000")), proxy_headers=False)
