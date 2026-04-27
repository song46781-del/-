#!/bin/bash
# Claude Code + Codex CLI 연동 설치 스크립트

set -e

echo "=== Claude Code + Codex 연동 설정 ==="

# 1. Codex CLI 설치
echo "[1/3] Codex CLI 설치 중..."
npm install -g @openai/codex

# 2. OpenAI API 키 설정 확인
if [ -z "$OPENAI_API_KEY" ]; then
  echo ""
  echo "[주의] OPENAI_API_KEY 환경 변수가 설정되지 않았습니다."
  echo "       다음 명령어로 설정해 주세요:"
  echo "       export OPENAI_API_KEY='your-openai-api-key'"
  echo "       또는 ~/.bashrc / ~/.zshrc에 추가하세요."
  echo ""
fi

# 3. Claude Code에 Codex MCP 서버 등록
echo "[2/3] Claude Code에 Codex MCP 서버 등록 중..."
claude mcp add codex -- npx -y codex-mcp-server

# 4. 연결 확인
echo "[3/3] 연결 상태 확인 중..."
claude mcp list

echo ""
echo "=== 설정 완료 ==="
echo ""
echo "사용 방법:"
echo "  claude 실행 후 다음 도구들을 사용할 수 있습니다:"
echo "  - mcp__codex__codex       : Codex AI 코딩 어시스턴트"
echo "  - mcp__codex__review      : 미커밋 변경사항 코드 리뷰"
echo "  - mcp__codex__websearch   : Codex 웹 검색"
echo "  - mcp__codex__listSessions: 활성 세션 목록"
echo "  - mcp__codex__ping        : 연결 상태 확인"
