// 클래스 하나를 들고 있는 가짜 서버 — 키 저장·스위치·보관처럼 클래스 상태를 바꾸는 요청이 오면 상태를 바꾸고, 이어지는 GET 은
// 바뀐 클래스를 돌려준다. 응답은 모두 `ClassOut` 스키마 꼴이다.
import type { components } from "@codemit/bff-client/schema";

import type { BffMock } from "./bff";
import { classOut, scoringCalculator, scoringCost, scoringModels } from "./fixtures";

type ClassOut = components["schemas"]["ClassOut"];

const NOW = "2026-12-03T09:00:00Z";

export function keyOf(apiKey: string): { masked: string; status: string; switchable: boolean } {
  return { masked: `…${apiKey.slice(-4)}`, status: "verified", switchable: true };
}

export function fakeClassServer(bff: BffMock, initial: Partial<ClassOut> = {}) {
  let current: ClassOut = classOut(initial);
  const server = {
    get klass() {
      return current;
    },
    set(patch: Partial<ClassOut>) {
      current = { ...current, ...patch };
    },
  };

  bff.on("get", "/api/classroom/classes/{class_id}", () => current);
  bff.on(
    "patch",
    "/api/classroom/classes/{class_id}",
    (call) => {
      current = { ...current, ...(call.body as Partial<ClassOut>) };
      return current;
    },
    200,
  );
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-cost", scoringCost());
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-models", scoringModels());
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-calculator", scoringCalculator());
  bff.on("get", "/api/classroom/classes/{class_id}/problems", []);
  bff.on("get", "/api/classroom/classes/{class_id}/members", []);

  bff.on(
    "put",
    "/api/classroom/classes/{class_id}/openai-key",
    (call) => {
      const apiKey = (call.body as { api_key: string }).api_key;
      const key = keyOf(apiKey);
      current = {
        ...current,
        has_openai_key: true,
        openai_key: key,
        openai_key_masked: key.masked,
        openai_key_status: "verified",
        scoring_connection_kind: "openai_key",
        scoring_connection_verified_at: NOW,
      };
      return current;
    },
    200,
  );
  bff.on(
    "put",
    "/api/classroom/classes/{class_id}/anthropic-key",
    (call) => {
      const key = keyOf((call.body as { api_key: string }).api_key);
      current = { ...current, anthropic_key: key };
      return current;
    },
    200,
  );
  bff.on(
    "put",
    "/api/classroom/classes/{class_id}/scoring-vendor",
    (call) => {
      const kind = (call.body as { kind: string }).kind;
      const vendor = kind === "anthropic_key" ? current.anthropic_key : current.openai_key;
      current = {
        ...current,
        scoring_connection_kind: kind,
        openai_key_masked: vendor?.masked ?? current.openai_key_masked,
      };
      return current;
    },
    200,
  );
  bff.on(
    "delete",
    "/api/classroom/classes/{class_id}/openai-key",
    () => {
      current = {
        ...current,
        has_openai_key: false,
        openai_key: null,
        openai_key_masked: null,
        openai_key_status: null,
        scoring_connection_kind: "none",
      };
      return current;
    },
    200,
  );
  bff.on(
    "delete",
    "/api/classroom/classes/{class_id}/anthropic-key",
    () => {
      current = { ...current, anthropic_key: null };
      return current;
    },
    200,
  );
  return server;
}
