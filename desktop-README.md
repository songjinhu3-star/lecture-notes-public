# 강의여백 데스크톱 실행

`start.ps1` 또는 `.venv/Scripts/python.exe run.py`로 서버를 시작한 뒤 http://127.0.0.1:8766 을 엽니다. Windows의 강의여백 바로가기는 독립 서버를 시작하고 전용 창을 엽니다. 서버와 기본 대화 저장소는 `NOTES_DATA_DIR`을 사용합니다. DB와 첨부·원본 파일은 같은 경로에 함께 보관하세요.

Roost 연동 요청은 루프백 HTTP를 사용합니다. 두 앱은 같은 사용자 계정의 `~/.local/share/roost-classroom/key`를 읽습니다. 별도 계정으로 운영할 때는 `CLASSROOM_BRIDGE_DIR`로 양쪽에 같은 키를 안전하게 배포하세요.
