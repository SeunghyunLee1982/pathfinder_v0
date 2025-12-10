#!/usr/bin/env python3
"""
Pathfinder v0 - Claude Code CLI 체인 실행기

Claude Code CLI를 순차 호출하여 작업을 단계별로 진행하는 워크플로우.
구조화된 instruction/output 스키마를 사용하여 상태 관리 및 재계획을 지원합니다.
"""

import argparse
import json
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional


# ============================================================================
# Configuration
# ============================================================================

SCRIPT_DIR = Path(__file__).parent
WORKSPACE_DIR = SCRIPT_DIR / "workspace"
SCHEMAS_DIR = SCRIPT_DIR / "schemas"
CLAUDE_TIMEOUT = 600  # 10분


# ============================================================================
# Claude CLI Execution
# ============================================================================

def run_claude(prompt: str, cwd: str = ".") -> str:
    """
    Claude Code CLI를 실행하고 결과를 반환합니다.
    """
    try:
        result = subprocess.run(
            [
                "claude",
                "-p", prompt,
                "--dangerously-skip-permissions"
            ],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=CLAUDE_TIMEOUT
        )

        if result.returncode != 0 and result.stderr:
            print(f"[Warning] Claude stderr: {result.stderr}", file=sys.stderr)

        return result.stdout

    except subprocess.TimeoutExpired:
        print(f"[Error] Claude CLI timed out after {CLAUDE_TIMEOUT}s", file=sys.stderr)
        return ""
    except FileNotFoundError:
        print("[Error] 'claude' command not found. Is Claude Code CLI installed?", file=sys.stderr)
        sys.exit(1)


# ============================================================================
# JSON Utilities
# ============================================================================

def extract_json(text: str) -> Optional[dict]:
    """텍스트에서 JSON을 추출합니다."""
    import re

    # ```json ... ``` 블록 찾기
    match = re.search(r'```json\s*(.*?)\s*```', text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # 그냥 JSON 파싱 시도
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # { } 블록 찾기
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    return None


def load_schema(name: str) -> dict:
    """스키마 파일을 로드합니다."""
    schema_file = SCHEMAS_DIR / f"{name}.json"
    if schema_file.exists():
        return json.loads(schema_file.read_text())
    return {}


# ============================================================================
# Session Management
# ============================================================================

def create_session(objective: str, project_root: Optional[str] = None) -> Path:
    """새 세션을 생성합니다."""
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    session_dir = WORKSPACE_DIR / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / "artifacts").mkdir(exist_ok=True)

    meta = {
        "session_id": session_id,
        "objective": objective,
        "project_root": project_root or str(Path.cwd()),
        "created_at": datetime.now().isoformat(),
        "status": "planning",
        "current_step": 0,
        "total_steps": 0
    }
    (session_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    print(f"[Session] Created: {session_id}")
    return session_dir


def get_latest_session() -> Optional[Path]:
    """가장 최근 세션을 반환합니다."""
    if not WORKSPACE_DIR.exists():
        return None
    sessions = sorted(WORKSPACE_DIR.iterdir(), reverse=True)
    return sessions[0] if sessions else None


def load_session(session_id: str) -> Optional[Path]:
    """세션 ID로 세션을 찾습니다."""
    session_dir = WORKSPACE_DIR / session_id
    if session_dir.exists():
        return session_dir
    for d in WORKSPACE_DIR.iterdir():
        if session_id in d.name:
            return d
    return None


def update_meta(session_dir: Path, updates: dict) -> None:
    """세션 메타데이터를 업데이트합니다."""
    meta_file = session_dir / "meta.json"
    meta = json.loads(meta_file.read_text()) if meta_file.exists() else {}
    meta.update(updates)
    meta_file.write_text(json.dumps(meta, indent=2, ensure_ascii=False))


# ============================================================================
# Planning Phase
# ============================================================================

PLANNING_PROMPT = """당신은 작업 계획을 세우는 역할입니다.

## 목표
{objective}

## 지시사항
위 목표를 달성하기 위한 단계별 계획을 세워주세요.
각 단계는 Claude Code CLI가 한 번의 호출로 수행할 수 있는 크기여야 합니다.

## 중요 고려사항
- 각 단계에서 사용자 입력이 필요할 수 있는지 (`may_need_input`) 표시
- 실패 시 전체 작업이 중단되어야 하는 중요 단계는 `critical: true` 표시
- 예상되는 산출물과 성공 기준 명시

## 출력 형식
반드시 아래 JSON 형식으로만 출력하세요:

```json
{{
  "objective": "목표 요약",
  "objective_analysis": {{
    "complexity": "low|medium|high",
    "key_challenges": ["도전 과제 1", "도전 과제 2"],
    "assumptions": ["가정 1", "가정 2"]
  }},
  "steps": [
    {{
      "id": 1,
      "description": "이 단계에서 할 일",
      "prompt": "Claude에게 전달할 구체적인 지시사항",
      "expected_output": {{
        "artifacts": ["예상 산출물"],
        "success_criteria": "성공 기준"
      }},
      "may_need_input": false,
      "critical": false
    }}
  ],
  "review_points": [],
  "success_criteria": "전체 작업 성공 기준"
}}
```
"""


def create_plan(session_dir: Path, objective: str) -> Optional[dict]:
    """작업 계획을 생성합니다."""
    print("[Planning] Creating execution plan...")

    prompt = PLANNING_PROMPT.format(objective=objective)
    output = run_claude(prompt, cwd=str(session_dir))

    plan = extract_json(output)
    if plan is None:
        print("[Error] Failed to parse plan", file=sys.stderr)
        print(f"[Debug] Raw output:\n{output[:500]}...", file=sys.stderr)
        return None

    # 계획 저장
    (session_dir / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False))

    total_steps = len(plan.get("steps", []))
    print(f"[Planning] Created plan with {total_steps} steps")

    update_meta(session_dir, {
        "status": "executing",
        "total_steps": total_steps
    })

    return plan


# ============================================================================
# Instruction Builder
# ============================================================================

def build_instruction(
    session_dir: Path,
    step: dict,
    plan: dict,
    accumulated_results: list[dict]
) -> dict:
    """구조화된 instruction을 생성합니다."""
    meta = json.loads((session_dir / "meta.json").read_text())
    session_id = meta["session_id"]
    step_id = step["id"]

    # input_data 구성
    input_data = []

    # 이전 단계 결과들을 input으로 추가
    for prev in accumulated_results:
        if prev.get("status") == "SUCCESS":
            # artifacts를 input_data로 추가
            artifacts = prev.get("artifacts", {})
            # artifacts가 list인 경우 dict로 변환
            if isinstance(artifacts, list):
                artifacts = {f"artifact_{i}": item for i, item in enumerate(artifacts)}
            elif not isinstance(artifacts, dict):
                artifacts = {}
            for name, path in artifacts.items():
                input_data.append({
                    "type": "artifact",
                    "path": path,
                    "source": {
                        "step_id": prev.get("step_id"),
                        "artifact_name": name
                    },
                    "description": prev.get("artifact_metadata", {}).get(name, {}).get("description", ""),
                    "content_guide": prev.get("artifact_metadata", {}).get(name, {}).get("content_guide", {})
                })

    instruction = {
        "task_id": f"{session_id}_step_{step_id}",
        "step_info": {
            "step_id": step_id,
            "description": step.get("description", ""),
            "prompt": step.get("prompt", ""),
            "total_steps": len(plan.get("steps", []))
        },
        "context": {
            "objective": plan.get("objective", ""),
            "input_data": input_data,
            "accumulated_results": [
                {
                    "step_id": r.get("step_id"),
                    "summary": r.get("summary", ""),
                    "artifacts": list(r.get("artifacts", {}).keys()) if isinstance(r.get("artifacts"), dict) else r.get("artifacts", [])
                }
                for r in accumulated_results
            ]
        },
        "execution": {
            "workspace": str(session_dir),
            "artifacts_dir": str(session_dir / "artifacts"),
            "project_root": meta.get("project_root", str(Path.cwd()))
        },
        "output_requirements": {
            "output_file": str(session_dir / f"step_{step_id}" / "output.json"),
            "output_schema": str(SCHEMAS_DIR / "output.json")
        }
    }

    return instruction


# ============================================================================
# Step Execution
# ============================================================================

STEP_PROMPT = """## 작업 지시

다음 instruction 파일을 읽고 작업을 수행하세요:
{instruction_file}

## 중요 사항
1. 작업 완료 후 반드시 `output.json` 파일을 지정된 경로에 작성하세요
2. output.json의 status 필드는 다음 중 하나여야 합니다:
   - SUCCESS: 작업 완료
   - PARTIAL: 부분 완료, 계속 진행 가능
   - FAILED: 실패, 복구 불가
   - BLOCKED: 외부 요인으로 블로킹됨
   - NEEDS_INPUT: 사용자 입력/결정 필요
   - NEEDS_REPLANNING: 계획 수정 필요

3. NEEDS_INPUT인 경우 `needs_input` 필드에 질문과 선택지를 포함하세요
4. BLOCKED인 경우 `blocker` 필드에 블로커 정보를 포함하세요
5. NEEDS_REPLANNING인 경우 `replanning` 필드에 수정 제안을 포함하세요

## Output Schema 요약
```json
{{
  "task_id": "instruction의 task_id",
  "step_id": 현재 단계 번호,
  "status": "SUCCESS|PARTIAL|FAILED|BLOCKED|NEEDS_INPUT|NEEDS_REPLANNING",
  "summary": "수행한 작업 요약",
  "details": "상세 내용 (마크다운)",
  "artifacts": {{"이름": "경로"}},
  "artifact_metadata": {{"이름": {{"format": "...", "description": "..."}}}},
  "needs_input": {{"question": "질문", "options": [...]}},
  "blocker": {{"type": "...", "description": "..."}},
  "replanning": {{"reason": "...", "suggested_changes": [...]}},
  "next_step_hints": {{"recommendations": [...], "warnings": [...]}}
}}
```
"""


def execute_step(
    session_dir: Path,
    plan: dict,
    step: dict,
    accumulated_results: list[dict]
) -> dict:
    """단일 step을 실행합니다."""
    step_id = step["id"]
    step_dir = session_dir / f"step_{step_id}"
    step_dir.mkdir(exist_ok=True)

    print(f"\n[Step {step_id}/{len(plan.get('steps', []))}] {step.get('description', '')}")

    # Instruction 생성 및 저장
    instruction = build_instruction(session_dir, step, plan, accumulated_results)
    instruction_file = step_dir / "instruction.json"
    instruction_file.write_text(json.dumps(instruction, indent=2, ensure_ascii=False))

    # Claude 실행
    prompt = STEP_PROMPT.format(instruction_file=str(instruction_file))
    raw_output = run_claude(prompt, cwd=str(session_dir))

    # Raw output 저장
    (step_dir / "raw_output.md").write_text(raw_output)

    # output.json 파싱 시도
    output_file = step_dir / "output.json"

    if output_file.exists():
        try:
            output = json.loads(output_file.read_text())
        except json.JSONDecodeError:
            output = create_fallback_output(step_id, raw_output, "Failed to parse output.json")
    else:
        # output.json이 없으면 raw output에서 추출 시도
        output = extract_json(raw_output)
        if output is None:
            output = create_fallback_output(step_id, raw_output, "No output.json produced")
        else:
            output_file.write_text(json.dumps(output, indent=2, ensure_ascii=False))

    # 필수 필드 보장
    output.setdefault("task_id", instruction["task_id"])
    output.setdefault("step_id", step_id)
    output.setdefault("status", "SUCCESS")
    output.setdefault("summary", "Step completed")

    print(f"[Step {step_id}] Status: {output.get('status')}")

    return output


def create_fallback_output(step_id: int, raw_output: str, reason: str) -> dict:
    """output.json이 없을 때 fallback output을 생성합니다."""
    return {
        "step_id": step_id,
        "status": "PARTIAL",
        "summary": f"Step completed but {reason}",
        "details": raw_output[:2000] if raw_output else "No output",
        "artifacts": {},
        "next_step_hints": {
            "warnings": [reason]
        }
    }


# ============================================================================
# Status Handlers
# ============================================================================

def handle_needs_input(session_dir: Path, output: dict) -> Optional[str]:
    """NEEDS_INPUT 상태 처리 - 사용자에게 질문하고 답변을 받습니다."""
    needs_input = output.get("needs_input", {})
    question = needs_input.get("question", "입력이 필요합니다.")
    options = needs_input.get("options", [])
    context = needs_input.get("context", "")
    default = needs_input.get("default", "")

    print(f"\n{'='*60}")
    print("[INPUT REQUIRED]")
    if context:
        print(f"\n배경: {context}")
    print(f"\n질문: {question}")

    if options:
        print("\n선택지:")
        for i, opt in enumerate(options, 1):
            label = opt.get("label", opt) if isinstance(opt, dict) else opt
            desc = opt.get("description", "") if isinstance(opt, dict) else ""
            print(f"  {i}. {label}")
            if desc:
                print(f"     ({desc})")
        print(f"  0. 직접 입력")

    print(f"{'='*60}")

    try:
        if options:
            choice = input(f"선택 [{default or '1'}]: ").strip() or default or "1"
            if choice == "0":
                return input("입력: ").strip()
            elif choice.isdigit() and 1 <= int(choice) <= len(options):
                opt = options[int(choice) - 1]
                return opt.get("id", opt.get("label", opt)) if isinstance(opt, dict) else opt
            else:
                return choice
        else:
            return input(f"입력 [{default}]: ").strip() or default
    except (EOFError, KeyboardInterrupt):
        print("\n[Cancelled by user]")
        return None


def handle_blocked(session_dir: Path, output: dict) -> str:
    """BLOCKED 상태 처리 - 사용자에게 해결 방법을 묻습니다."""
    blocker = output.get("blocker", {})
    blocker_type = blocker.get("type", "unknown")
    description = blocker.get("description", "Unknown blocker")
    hints = blocker.get("resolution_hints", [])
    can_skip = blocker.get("can_skip", False)

    print(f"\n{'='*60}")
    print(f"[BLOCKED] Type: {blocker_type}")
    print(f"\n설명: {description}")

    if hints:
        print("\n해결 방안:")
        for hint in hints:
            print(f"  - {hint}")

    print(f"\n옵션:")
    print(f"  1. 문제를 해결한 후 재시도")
    print(f"  2. 이 단계 건너뛰기" + (" (권장하지 않음)" if not can_skip else ""))
    print(f"  3. 작업 중단")
    print(f"{'='*60}")

    try:
        choice = input("선택 [1]: ").strip() or "1"
        return {"1": "retry", "2": "skip", "3": "abort"}.get(choice, "retry")
    except (EOFError, KeyboardInterrupt):
        return "abort"


def handle_needs_replanning(session_dir: Path, plan: dict, output: dict, current_step: int) -> Optional[dict]:
    """NEEDS_REPLANNING 상태 처리 - 계획을 수정합니다."""
    replanning = output.get("replanning", {})
    reason = replanning.get("reason", "Unknown reason")
    suggested_changes = replanning.get("suggested_changes", [])
    new_steps = replanning.get("new_steps", [])

    print(f"\n{'='*60}")
    print("[REPLANNING NEEDED]")
    print(f"\n이유: {reason}")

    if suggested_changes:
        print("\n제안된 변경:")
        for change in suggested_changes:
            action = change.get("action", "modify")
            step_id = change.get("step_id", "?")
            desc = change.get("description", "")
            print(f"  - [{action}] Step {step_id}: {desc}")

    if new_steps:
        print("\n추가될 단계:")
        for ns in new_steps:
            print(f"  - {ns.get('description', 'New step')}")

    print(f"\n옵션:")
    print(f"  1. 제안된 변경 수락")
    print(f"  2. 현재 계획 유지")
    print(f"  3. 직접 수정 (미구현)")
    print(f"{'='*60}")

    try:
        choice = input("선택 [1]: ").strip() or "1"
    except (EOFError, KeyboardInterrupt):
        return None

    if choice != "1":
        return plan

    # 계획 수정 적용
    steps = plan.get("steps", [])

    # 기존 단계 수정
    for change in suggested_changes:
        action = change.get("action")
        target_id = change.get("step_id")

        if action == "remove":
            steps = [s for s in steps if s["id"] != target_id]
        elif action == "modify" and "new_prompt" in change:
            for s in steps:
                if s["id"] == target_id:
                    s["prompt"] = change.get("new_prompt", s["prompt"])
                    s["description"] = change.get("new_description", s["description"])

    # 새 단계 추가
    for ns in new_steps:
        insert_after = ns.get("insert_after", current_step)
        new_step = {
            "id": 0,  # 나중에 재할당
            "description": ns.get("description", ""),
            "prompt": ns.get("prompt", ""),
            "may_need_input": ns.get("may_need_input", False),
            "critical": ns.get("critical", False)
        }

        # 삽입 위치 찾기
        insert_idx = len(steps)
        for i, s in enumerate(steps):
            if s["id"] > insert_after:
                insert_idx = i
                break
        steps.insert(insert_idx, new_step)

    # ID 재할당
    for i, s in enumerate(steps, 1):
        s["id"] = i

    plan["steps"] = steps

    # 저장
    (session_dir / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False))
    print(f"[Replanning] Plan updated. New total: {len(steps)} steps")

    return plan


# ============================================================================
# Main Execution Loop
# ============================================================================

def execute_plan(session_dir: Path, plan: dict, start_step: int = 1) -> None:
    """계획을 실행합니다."""
    steps = plan.get("steps", [])

    # review_points가 int 리스트일 수도, dict 리스트일 수도 있음
    raw_review_points = plan.get("review_points", [])
    review_points = set()
    for rp in raw_review_points:
        if isinstance(rp, int):
            review_points.add(rp)
        elif isinstance(rp, dict):
            # {"after_step": N, ...} 형태 처리
            review_points.add(rp.get("after_step", rp.get("step_id", 0)))
    accumulated_results: list[dict] = []

    # 이전 결과 로드 (재개 시)
    if start_step > 1:
        for i in range(1, start_step):
            output_file = session_dir / f"step_{i}" / "output.json"
            if output_file.exists():
                accumulated_results.append(json.loads(output_file.read_text()))

    current_step_idx = 0
    while current_step_idx < len(steps):
        step = steps[current_step_idx]
        step_id = step["id"]

        if step_id < start_step:
            current_step_idx += 1
            continue

        # Step 실행
        output = execute_step(session_dir, plan, step, accumulated_results)
        status = output.get("status", "SUCCESS")

        # 상태별 처리
        if status == "NEEDS_INPUT":
            user_input = handle_needs_input(session_dir, output)
            if user_input is None:
                print("[Aborted] User cancelled input")
                update_meta(session_dir, {"status": "paused", "current_step": step_id})
                return

            # 사용자 입력을 포함하여 재실행
            step["prompt"] += f"\n\n[사용자 입력]: {user_input}"
            output = execute_step(session_dir, plan, step, accumulated_results)
            status = output.get("status", "SUCCESS")

        if status == "BLOCKED":
            action = handle_blocked(session_dir, output)
            if action == "abort":
                update_meta(session_dir, {"status": "blocked", "current_step": step_id})
                return
            elif action == "skip":
                output["status"] = "SKIPPED"
                output["summary"] = f"Skipped due to blocker: {output.get('blocker', {}).get('description', 'unknown')}"
            elif action == "retry":
                continue  # 같은 step 재실행

        if status == "NEEDS_REPLANNING":
            new_plan = handle_needs_replanning(session_dir, plan, output, step_id)
            if new_plan is None:
                update_meta(session_dir, {"status": "paused", "current_step": step_id})
                return
            plan = new_plan
            steps = plan.get("steps", [])
            # 현재 step부터 계속 (step_id가 변경되었을 수 있음)
            continue

        if status == "FAILED":
            if step.get("critical", False):
                print(f"[FATAL] Critical step {step_id} failed. Aborting.")
                update_meta(session_dir, {"status": "failed", "current_step": step_id})
                return
            else:
                print(f"[Warning] Step {step_id} failed, but not critical. Continuing...")

        # 결과 누적
        accumulated_results.append(output)
        update_meta(session_dir, {"current_step": step_id})

        # 중간 검토
        if step_id in review_points:
            should_continue = review_progress(session_dir, plan, step_id, accumulated_results)
            if not should_continue:
                update_meta(session_dir, {"status": "paused"})
                return
            # 계획이 수정되었을 수 있음
            plan = json.loads((session_dir / "plan.json").read_text())
            steps = plan.get("steps", [])

        current_step_idx += 1

    # 완료
    finalize_session(session_dir, plan, accumulated_results)


# ============================================================================
# Review Phase
# ============================================================================

REVIEW_PROMPT = """## 작업 진행 상황 검토

### 목표
{objective}

### 완료된 단계
{completed}

### 남은 단계
{remaining}

### 결과 요약
{results}

---
진행 상황을 검토하고 결정하세요:

```json
{{
  "decision": "continue|modify|stop",
  "reason": "결정 이유",
  "modified_steps": []
}}
```
"""


def review_progress(session_dir: Path, plan: dict, current_step: int, results: list[dict]) -> bool:
    """진행 상황을 검토합니다."""
    print(f"\n[Review] Reviewing after step {current_step}...")

    steps = plan.get("steps", [])
    completed = [s for s in steps if s["id"] <= current_step]
    remaining = [s for s in steps if s["id"] > current_step]

    completed_text = "\n".join([f"- Step {s['id']}: {s['description']}" for s in completed])
    remaining_text = "\n".join([f"- Step {s['id']}: {s['description']}" for s in remaining]) or "없음"

    results_text = "\n".join([
        f"- Step {r.get('step_id')}: [{r.get('status')}] {r.get('summary', '')[:100]}"
        for r in results
    ])

    prompt = REVIEW_PROMPT.format(
        objective=plan.get("objective", ""),
        completed=completed_text,
        remaining=remaining_text,
        results=results_text
    )

    output = run_claude(prompt, cwd=str(session_dir))
    review = extract_json(output)

    if review is None:
        print("[Review] Failed to parse review, continuing...")
        return True

    decision = review.get("decision", "continue")
    print(f"[Review] Decision: {decision} - {review.get('reason', '')}")

    if decision == "stop":
        return False

    if decision == "modify" and review.get("modified_steps"):
        modified = review["modified_steps"]
        new_steps = [s for s in steps if s["id"] <= current_step] + modified
        for i, s in enumerate(new_steps, 1):
            s["id"] = i
        plan["steps"] = new_steps
        (session_dir / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False))
        print(f"[Review] Plan modified. New total: {len(new_steps)} steps")

    return True


# ============================================================================
# Finalization
# ============================================================================

SUMMARY_PROMPT = """## 작업 완료 요약

### 목표
{objective}

### 수행된 단계
{steps}

### 결과
{results}

---
최종 요약을 작성하세요:
- 달성한 것
- 생성된 산출물
- 후속 작업 제안
"""


def finalize_session(session_dir: Path, plan: dict, results: list[dict]) -> None:
    """세션을 완료합니다."""
    print("\n[Finalize] Generating final summary...")

    steps_text = "\n".join([
        f"- Step {r.get('step_id')}: [{r.get('status')}] {r.get('summary', '')}"
        for r in results
    ])

    # 모든 artifacts 수집
    all_artifacts = {}
    for r in results:
        all_artifacts.update(r.get("artifacts", {}))

    artifacts_text = "\n".join([f"- {name}: {path}" for name, path in all_artifacts.items()]) or "없음"

    prompt = SUMMARY_PROMPT.format(
        objective=plan.get("objective", ""),
        steps=steps_text,
        results=f"### 산출물\n{artifacts_text}"
    )

    summary = run_claude(prompt, cwd=str(session_dir))
    (session_dir / "final_summary.md").write_text(summary)

    # 최종 결과 저장
    final_result = {
        "status": "completed",
        "objective": plan.get("objective"),
        "total_steps": len(results),
        "successful_steps": len([r for r in results if r.get("status") == "SUCCESS"]),
        "artifacts": all_artifacts,
        "completed_at": datetime.now().isoformat()
    }
    (session_dir / "final_result.json").write_text(json.dumps(final_result, indent=2, ensure_ascii=False))

    update_meta(session_dir, {"status": "completed", "completed_at": datetime.now().isoformat()})

    print(f"\n{'='*60}")
    print("[Complete] Session finished!")
    print(f"Summary: {session_dir}/final_summary.md")
    print(f"Result: {session_dir}/final_result.json")
    print(f"{'='*60}")
    print(summary[:1500])
    if len(summary) > 1500:
        print("...(truncated)")


# ============================================================================
# CLI
# ============================================================================

def show_status(session_dir: Path) -> None:
    """세션 상태를 출력합니다."""
    meta_file = session_dir / "meta.json"
    if not meta_file.exists():
        print("[Error] No session found")
        return

    meta = json.loads(meta_file.read_text())

    print(f"\n{'='*60}")
    print(f"Session: {meta.get('session_id')}")
    print(f"Status: {meta.get('status')}")
    print(f"Objective: {meta.get('objective', 'N/A')[:80]}")
    print(f"Progress: {meta.get('current_step', 0)}/{meta.get('total_steps', '?')} steps")
    print(f"Created: {meta.get('created_at')}")

    if meta.get("status") == "completed":
        print(f"Completed: {meta.get('completed_at')}")

    print(f"{'='*60}\n")


def main():
    parser = argparse.ArgumentParser(
        description="Pathfinder v0 - Claude Code CLI Chain Executor",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python pathfinder.py "FastAPI로 TODO 앱 만들어줘"
  python pathfinder.py -f requirements.md
  python pathfinder.py --status
  python pathfinder.py --resume <session_id>
        """
    )

    parser.add_argument("objective", nargs="?", help="작업 목표")
    parser.add_argument("-f", "--file", help="작업 목표가 담긴 파일")
    parser.add_argument("-p", "--project", help="프로젝트 루트 디렉토리")
    parser.add_argument("--resume", metavar="SESSION", help="세션 재개")
    parser.add_argument("--status", action="store_true", help="세션 상태 확인")
    parser.add_argument("--list", action="store_true", help="세션 목록")

    args = parser.parse_args()

    if args.list:
        if not WORKSPACE_DIR.exists():
            print("No sessions found.")
            return
        for d in sorted(WORKSPACE_DIR.iterdir(), reverse=True):
            meta_file = d / "meta.json"
            if meta_file.exists():
                meta = json.loads(meta_file.read_text())
                print(f"{d.name}: [{meta.get('status')}] {meta.get('objective', '')[:50]}")
        return

    if args.status:
        session = get_latest_session()
        if session:
            show_status(session)
        else:
            print("No sessions found.")
        return

    if args.resume:
        session_dir = load_session(args.resume)
        if not session_dir:
            print(f"[Error] Session not found: {args.resume}")
            return

        plan_file = session_dir / "plan.json"
        meta_file = session_dir / "meta.json"

        if not plan_file.exists():
            print("[Error] No plan in session")
            return

        plan = json.loads(plan_file.read_text())
        meta = json.loads(meta_file.read_text())

        start_step = meta.get("current_step", 0) + 1
        print(f"[Resume] From step {start_step}")
        execute_plan(session_dir, plan, start_step)
        return

    # 새 작업
    objective = args.objective
    if args.file:
        file_path = Path(args.file)
        if not file_path.exists():
            print(f"[Error] File not found: {args.file}")
            return
        objective = file_path.read_text()

    if not objective:
        parser.print_help()
        return

    session_dir = create_session(objective, args.project)
    plan = create_plan(session_dir, objective)

    if not plan:
        print("[Error] Failed to create plan")
        return

    print("\n[Execution] Starting...")
    execute_plan(session_dir, plan)


if __name__ == "__main__":
    main()
