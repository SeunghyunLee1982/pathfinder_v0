# Pathfinder v0

Claude Code CLI를 체인 방식으로 호출하여 복잡한 작업을 단계별로 분할 실행하는 오케스트레이션 프레임워크입니다.

## 개요

Pathfinder v0는 다음과 같은 워크플로우를 자동화합니다:

1. 사용자가 작업 목표를 입력
2. Claude가 목표를 분석하여 단계별 실행 계획 생성
3. 각 단계를 순차적으로 실행하며 결과 누적
4. 중간에 사용자 입력이 필요하거나 계획 수정이 필요한 경우 자동 처리
5. 최종 결과 요약 생성

## 주요 기능

| 기능 | 설명 |
|------|------|
| **자동 계획 수립** | 목표 분석 후 단계별 실행 계획 자동 생성 |
| **순차 실행** | 각 step을 Claude CLI로 실행하고 결과 누적 |
| **NEEDS_INPUT** | 사용자 입력/결정이 필요할 때 질문 표시 |
| **BLOCKED** | 블로커 발생 시 retry/skip/abort 선택 |
| **NEEDS_REPLANNING** | 계획 수정이 필요할 때 자동 재계획 |
| **중간 검토** | 지정된 단계 후 자동 검토 및 계획 조정 |
| **세션 관리** | pause/resume으로 작업 중단/재개 |

## 설치

### 요구사항

- Python 3.10+
- [Claude Code CLI](https://claude.ai/claude-code) 설치 및 인증 완료

### 설치 방법

```bash
git clone <repository-url>
cd pathfinder_v0
```

별도의 의존성 설치는 필요하지 않습니다 (Python 표준 라이브러리만 사용).

## 사용법

### 기본 실행

```bash
# 텍스트로 목표 입력
python pathfinder.py "FastAPI로 TODO 앱 만들어줘"

# 파일에서 목표 읽기
python pathfinder.py -f requirements.md

# 프로젝트 디렉토리 지정
python pathfinder.py -p ./my_project "REST API 서버 구축"
```

### 세션 관리

```bash
# 세션 목록 보기
python pathfinder.py --list

# 최근 세션 상태 확인
python pathfinder.py --status

# 중단된 세션 재개
python pathfinder.py --resume <session_id>
```

### CLI 옵션

| 옵션 | 설명 |
|------|------|
| `objective` | 작업 목표 (텍스트) |
| `-f, --file` | 작업 목표가 담긴 파일 |
| `-p, --project` | 프로젝트 루트 디렉토리 |
| `--resume` | 기존 세션 재개 |
| `--status` | 최근 세션 상태 확인 |
| `--list` | 모든 세션 목록 |

## 프로젝트 구조

```
pathfinder_v0/
├── pathfinder.py           # 메인 오케스트레이터 스크립트
├── schemas/
│   ├── instruction.json    # 작업 지시 스키마
│   ├── output.json         # 결과 출력 스키마
│   └── plan.json           # 실행 계획 스키마
├── workspace/              # 세션 저장소
│   └── {session_id}/
│       ├── meta.json       # 세션 메타데이터
│       ├── plan.json       # 실행 계획
│       ├── step_1/
│       │   ├── instruction.json
│       │   ├── output.json
│       │   └── raw_output.md
│       ├── step_2/
│       │   └── ...
│       ├── artifacts/      # 생성된 산출물
│       ├── final_summary.md
│       └── final_result.json
└── README.md
```

## 출력 상태 코드

각 step 실행 후 Claude는 다음 상태 중 하나를 반환합니다:

| 상태 | 설명 | 처리 방식 |
|------|------|----------|
| `SUCCESS` | 작업 완료 | 다음 step으로 진행 |
| `PARTIAL` | 부분 완료 | 계속 진행 |
| `FAILED` | 실패 | critical이면 중단, 아니면 계속 |
| `BLOCKED` | 외부 블로커 | 사용자에게 retry/skip/abort 선택 요청 |
| `NEEDS_INPUT` | 사용자 입력 필요 | 질문 표시 → 답변 받아 재실행 |
| `NEEDS_REPLANNING` | 계획 수정 필요 | 제안 표시 → 승인 후 계획 수정 |

## 예제

### 예제 1: 웹 애플리케이션 생성

```bash
python pathfinder.py "사용자 인증과 TODO 관리 기능이 있는 FastAPI 앱을 만들어줘"
```

실행 흐름:
1. Claude가 11단계 계획 생성
2. Step 1에서 기술 스택 선택 질문 (NEEDS_INPUT)
3. 사용자가 선택 후 계속 진행
4. Step 9 후 중간 검토 (자동)
5. 모든 단계 완료 후 최종 요약 생성

### 예제 2: 세션 재개

```bash
# 작업 중 Ctrl+C로 중단된 경우
python pathfinder.py --list
# 출력: 20251209_143052_abc123: [paused] 사용자 인증...

python pathfinder.py --resume 20251209_143052_abc123
# 중단된 지점부터 계속 진행
```

## 스키마 구조

### instruction.json (작업 지시)

```json
{
  "task_id": "session_step_1",
  "step_info": {
    "step_id": 1,
    "description": "프로젝트 구조 생성",
    "prompt": "FastAPI 프로젝트 구조를 생성해주세요..."
  },
  "context": {
    "objective": "전체 목표",
    "input_data": [...],
    "accumulated_results": [...]
  },
  "execution": {
    "workspace": "/path/to/workspace",
    "artifacts_dir": "/path/to/artifacts",
    "project_root": "/path/to/project"
  },
  "output_requirements": {
    "output_file": "/path/to/output.json"
  }
}
```

### output.json (실행 결과)

```json
{
  "task_id": "session_step_1",
  "step_id": 1,
  "status": "SUCCESS",
  "summary": "프로젝트 구조 생성 완료",
  "details": "상세 내용 (마크다운)",
  "artifacts": {
    "main_py": "/path/to/main.py"
  },
  "artifact_metadata": {
    "main_py": {
      "format": "python",
      "description": "FastAPI 메인 애플리케이션"
    }
  },
  "next_step_hints": {
    "recommendations": ["다음 단계 권장사항"],
    "warnings": ["주의사항"]
  }
}
```

### NEEDS_INPUT 출력 예시

```json
{
  "status": "NEEDS_INPUT",
  "needs_input": {
    "question": "어떤 데이터베이스를 사용할까요?",
    "options": [
      {"id": "sqlite", "label": "SQLite", "description": "개발용, 설치 불필요"},
      {"id": "postgres", "label": "PostgreSQL", "description": "프로덕션 권장"}
    ],
    "default": "sqlite"
  }
}
```

## 설정

`pathfinder.py` 상단에서 설정 변경 가능:

```python
WORKSPACE_DIR = Path(__file__).parent / "workspace"  # 세션 저장 위치
CLAUDE_TIMEOUT = 600  # Claude CLI 타임아웃 (초)
```

## 제한사항

- Claude Code CLI가 설치되어 있어야 합니다
- `--dangerously-skip-permissions` 옵션을 사용하므로 신뢰할 수 있는 환경에서만 실행하세요
- 각 step의 타임아웃은 기본 10분입니다

## 라이선스

MIT License
