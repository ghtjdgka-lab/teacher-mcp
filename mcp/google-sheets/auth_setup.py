"""최초 1회 실행해서 Google OAuth 인증을 완료합니다."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from api import _creds

if __name__ == "__main__":
    creds = _creds()
    print("✅ 인증 완료! token.json 저장됨")
    print(f"   이메일 접근 범위: {creds.scopes}")
