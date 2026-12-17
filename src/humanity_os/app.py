    @app.get("/v1/reasoning/runs/{run_id}", response_model=ReasoningRun)
    def get_reasoning_run(run_id: str, request: Request) -> ReasoningRun:
        result = reasoning.get(
            run_id,
            workspace_id=request.state.workspace_id or OWNER_WORKSPACE_ID,
            principal_id=request.state.principal_id or OWNER_PRINCIPAL_ID,
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Reasoning run not found")
        return result

    @app.post(
        "/v1/evidence-independence/analyze",
        response_model=EvidenceIndependenceReport,
    )
    def analyze_evidence_independence(
        payload: IndependenceQuery, request: Request