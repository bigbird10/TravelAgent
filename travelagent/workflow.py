"""Coordinate discovery, explicit selection, and verification."""

import asyncio
from datetime import date

from travelagent.intake import merge_request
from travelagent.providers import ProviderError
from travelagent.session import StaleState
from travelagent.telemetry import provider_operation


class Workflow:
    def __init__(self, store, discovery, verifier, planner, *, suggestion=None):
        self.store = store
        self.discovery = discovery
        self.verifier = verifier
        self.planner = planner
        self.suggestion = suggestion

    def _commit(self, session_id, revision, state, *, verified=None, verified_version=None):
        request = state.get("request", {})
        summary = {
            "trip": {key: request[key] for key in (
                "origin", "destination", "start_date", "end_date", "travelers", "budget_fen", "budget_kind",
            ) if key in request},
            "phase": state.get("phase"),
            "selected": [item["name"] for item in state.get("selected", [])],
        }
        versions = state.get("versions", [])
        if versions:
            summary["latest_version"] = versions[-1]["number"]
        auxiliary = {"summary": summary}
        if verified is not None:
            auxiliary["tool_result"] = {
                "candidate_version": verified_version,
                **verified,
            }
        return self.store.save(session_id, revision, state, user_action=True, auxiliary=auxiliary)

    async def intake(self, session_id, patch, today: date, *, expected_revision=None):
        state = self.store.load(session_id)
        if expected_revision is not None and state["revision"] != expected_revision:
            raise StaleState
        request, issues = merge_request(state.get("request", {}), patch, today)
        revision = state["revision"]
        version = state.get("candidate_version", 0) + 1
        next_state = {
            **state, "request": request, "selected": [], "candidate_version": version,
            "candidates": [], "issues": issues, "discovery_issue": None, "conflict": None,
        }
        next_state.pop("retry_verification", None)
        next_state.pop("generation_failure", None)
        if issues:
            next_state["phase"] = "clarification"
        else:
            try:
                next_state["candidates"] = await self.discovery.search(request)
            except ProviderError as error:
                next_state["discovery_issue"] = error.status
            next_state["phase"] = (
                "selection" if next_state["candidates"] else "fallback"
            )
        return self._commit(session_id, revision, next_state)

    def supply_candidates(self, session_id, candidate_version, candidates):
        state = self._selection_state(session_id, candidate_version, "fallback")
        if not candidates or len({item["id"] for item in candidates}) != len(candidates):
            raise ValueError("Provide unique fallback candidates")
        return self._commit(session_id, state["revision"], {
            **state, "candidate_version": candidate_version + 1,
            "phase": "selection", "candidates": candidates,
        })

    def reselect(self, session_id, expected_revision):
        state = self.store.load(session_id)
        attempt = state.get("retry_verification", {})
        if (state["revision"] != expected_revision
                or (state.get("phase") != "plan" and attempt.get("operation") not in {"selection", "replacement"})):
            raise StaleState
        state.pop("retry_verification", None)
        if attempt.get("operation") == "selection":
            state["selected"] = [candidate for candidate in state["candidates"]
                                 if candidate["id"] in attempt["candidate_ids"]]
        return self._commit(session_id, expected_revision, {
            **state, "phase": "selection", "candidate_version": state["candidate_version"] + 1,
            "generation_failure": None,
            "conflict": None,
        })

    async def retry(self, session_id, expected_revision):
        state = self.store.load(session_id)
        attempt = state.get("retry_verification")
        if state["revision"] != expected_revision or not attempt:
            raise StaleState
        if attempt["operation"] == "selection":
            return await self.select(session_id, attempt, compare=attempt["compare"], expected_revision=expected_revision)
        if attempt["operation"] == "replacement":
            return await self.replace(session_id, attempt, expected_revision=expected_revision)
        return await self.revise_lodging(session_id, attempt["version"], attempt["name"],
                                         allow_reschedule=attempt.get("allow_reschedule", False),
                                         expected_revision=expected_revision)

    def _selection_state(self, session_id, candidate_version, phase):
        state = self.store.load(session_id)
        phases = {"selection", "conflict"} if phase == "selection" else {phase}
        if state.get("phase") not in phases or state.get("candidate_version") != candidate_version:
            raise ValueError("Selection is stale or unavailable")
        return state

    async def select(self, session_id, selection, *, compare=False, expected_revision=None):
        state = self._selection_state(session_id, selection["candidate_version"], "selection")
        if ((expected_revision is not None and state["revision"] != expected_revision)
                or (expected_revision is None and state.get("retry_verification"))):
            raise StaleState
        ids = selection["candidate_ids"]
        candidates = {item["id"]: item for item in state["candidates"]}
        if not ids or len(set(ids)) != len(ids) or any(item not in candidates for item in ids):
            raise ValueError("Choose valid and unique candidates")
        selected = [candidates[item] for item in ids]
        attempt = {"operation": "selection", "candidate_version": selection["candidate_version"],
                   "candidate_ids": ids, "compare": compare}
        return await self._verify_and_plan(session_id, state, selected, compare, attempt)

    async def replace(self, session_id, command, *, expected_revision=None):
        state = self.store.load(session_id)
        conflict = state.get("conflict") or {}
        revision = command["revision"] if expected_revision is None else expected_revision
        if (state["revision"] != revision or state.get("phase") not in ({"conflict", "plan"} if self.suggestion else {"conflict"})
                or state.get("candidate_version") != command["candidate_version"]
                or (state.get("phase") == "conflict" and not any(
                    issue["code"] == "budget_exceeded" for issue in conflict.get("conflicts", [])))
                or (expected_revision is None and state.get("retry_verification"))):
            raise StaleState
        old_id, new_id = command["replace_id"], command["candidate_id"]
        selected = {item["id"]: item for item in state["selected"]}
        old = selected.get(old_id)
        new = next((item for item in state["candidates"] if item["id"] == new_id), None)
        if (old is None or new is None or new_id in selected
                or old["category"] not in {"attraction", "restaurant", "hotel"}
                or new["category"] != old["category"]):
            raise ValueError("Choose an unselected candidate of the same category")
        updated = [new if item["id"] == old_id else item for item in state["selected"]]
        attempt = {**command, "operation": "replacement"}
        context = self.store.context(session_id)
        reference = context.get("tool_reference")
        previous = self.store.tool_result(session_id, reference) if reference else None
        if previous and previous.get("candidate_version") != (
                state["candidate_version"] if self.suggestion and state.get("phase") == "plan"
                else state["candidate_version"] - 1):
            previous = None
        return await self._verify_and_plan(session_id, state, updated, state.get("compare", False), attempt,
                                           previous=previous)

    async def revise_lodging(self, session_id, expected_version, name, *,
                             allow_reschedule=False, expected_revision=None):
        state = self.store.load(session_id)
        if ((expected_revision is not None and state["revision"] != expected_revision)
                or (expected_revision is None and state.get("retry_verification"))):
            raise StaleState
        versions = state.get("versions", [])
        if state.get("phase") != "plan" or not versions or versions[-1]["number"] != expected_version:
            raise ValueError("Plan is stale or unavailable")
        manual = {
            "id": f"manual-hotel-{expected_version}", "name": name,
            "category": "hotel", "reason": "用户提供", "evidence": [],
        }
        selected = [item for item in state["selected"]
                    if item["category"] not in ("hotel", "lodging", "accommodation")]
        selected.append(manual)
        locked = {
            item["candidate_id"]: {"start": item["start"], "end": item["end"]}
            for day in versions[-1]["result"].get("days", [])
            for item in day["activities"]
        }
        attempt = {"operation": "lodging", "version": expected_version, "name": name,
                   "allow_reschedule": allow_reschedule}
        return await self._verify_and_plan(session_id, state, selected, False, attempt, locked=locked)

    async def _verify_and_plan(self, session_id, state, selected, compare, attempt, *, locked=None, previous=None):
        state.pop("retry_verification", None)
        running = self.store.save(session_id, state["revision"], {
            **state, "phase": "verifying", "selected": selected,
            "verification_attempt": attempt, "compare": compare,
        }, checkpoint=True)
        try:
            if self.suggestion is not None:
                result, verified = await self._suggest(session_id, running, selected, compare, attempt, locked, previous)
                if result.get("status") == "failed":
                    next_state = {
                        **state, "selected": state.get("selected", []) if state.get("versions") else selected,
                        "generation_failure": {**result, "evidence": verified.get("evidence", []),
                                                       "missing": verified.get("missing", []), "facts": verified},
                        "retry_verification": attempt,
                    }
                    return self.store.save(session_id, running["revision"], next_state)
            else:
                with provider_operation("stage", "workflow", "verify"):
                    if previous:
                        verified = await self.verifier.verify(running["request"], selected, previous=previous)
                    else:
                        verified = await self.verifier.verify(running["request"], selected)
                planning_input = verified if locked is None else {**verified, "locked": locked}
                result = self.planner(running["request"], selected, planning_input, compare=compare)
                if (locked and attempt.get("allow_reschedule") and result.get("status") == "conflict"
                        and any(issue["code"] in {"schedule_conflict", "lodging_transfer", "rail_transfer", "search_limit"}
                                for issue in result.get("conflicts", []))):
                    result = {**self.planner(running["request"], selected, verified, compare=compare),
                              "reschedule_attempted": True}
            versions = running.get("versions", [])
            if result.get("status") == "conflict":
                next_state = {
                    **(running if locked is None else state),
                    "phase": "conflict" if locked is None else "plan", "conflict": result,
                }
                if locked is None:
                    next_state["candidate_version"] += 1
            else:
                version = {"number": len(versions) + 1, "parent": len(versions) or None, "result": result}
                next_state = {**running, "phase": "plan", "conflict": None, "versions": [*versions, version]}
            next_state.pop("verification_attempt", None)
            next_state.pop("generation_failure", None)
            return self._commit(session_id, running["revision"], next_state, verified=verified,
                                verified_version=running["candidate_version"])
        except (Exception, asyncio.CancelledError):
            try:
                self.store.save(session_id, running["revision"],
                                {**state, "retry_verification": attempt}, rollback=True)
            except StaleState:
                pass
            raise

    async def _suggest(self, session_id, running, selected, compare, attempt, locked, previous):
        if previous is None:
            previous = (running.get("generation_failure") or {}).get("facts")
            if previous is None:
                reference = self.store.context(session_id).get("tool_reference")
                previous = self.store.tool_result(session_id, reference) if reference else None
            if previous and previous.get("candidate_version") not in {
                    running["candidate_version"],
                    running["candidate_version"] - 1 if running.get("conflict") else running["candidate_version"],
            }:
                selected_scope = [{"id": item["id"], "name": item["name"], "category": item["category"]}
                                  for item in selected]
                if (previous.get("selected_scope") != selected_scope
                        or previous.get("query_scope") != running["request"]):
                    previous = None
        verified = {}

        async def supplement(current, queries):
            nonlocal verified
            verified = await self.verifier.supplement(
                running["request"], selected, current, queries, result_sink=verified,
            )
            return verified

        try:
            async with asyncio.timeout(self.suggestion.timeout):
                with provider_operation("stage", "workflow", "prefetch"):
                    verified = await self.verifier.prefetch(
                        running["request"], selected, previous=previous, result_sink=verified,
                    )
                verified["candidate_version"] = running["candidate_version"]
                versions = running.get("versions", [])
                with provider_operation("stage", "model", "suggest"):
                    result = await self.suggestion.suggest(
                        running["request"], selected, verified, compare=compare,
                        previous=versions[-1]["result"] if versions else None, locked=locked,
                        allow_reschedule=attempt.get("allow_reschedule", False), supplement=supplement,
                    )
                return result, verified
        except TimeoutError:
            return {"status": "failed", "reason": "timeout"}, verified
