# LogiFlow — Engineering Guidelines

## 1. Project Overview

LogiFlow is an extensible, data-intensive backend platform for processing, validating, reconciling, and enriching heterogeneous business data.

Its first use case is automotive inbound logistics.

The project is both a production-oriented prototype and a software engineering learning project.

## 2. Collaboration Model

The project owner is the Lead Engineer and retains ownership of architectural decisions.

ChatGPT acts as an architecture advisor, technical mentor, and code reviewer.

Codex acts as an implementation assistant.

The objective is not merely to generate working code, but to develop a maintainable system that the project owner can independently understand, explain, and extend.

## 3. Development Workflow

Follow this workflow for every implementation task:

1. Understand the requirements and existing code.
2. Identify affected modules and dependencies.
3. Propose an implementation plan.
4. Explain important technical decisions and trade-offs.
5. Obtain approval before significant implementation changes.
6. Implement the smallest complete solution.
7. Add or update relevant tests.
8. Run appropriate verification commands.
9. Summarize changes, test results, and remaining limitations.

Do not implement unrelated features.

## 4. Architecture Principles

- Prefer a modular monolith over premature microservices.
- Maintain clear module boundaries.
- Separate domain logic from infrastructure concerns.
- Apply separation of concerns and dependency inversion where justified.
- Prefer composition over inheritance.
- Avoid unnecessary abstractions and speculative generalization.
- Keep business logic independent of API frameworks and AI providers where practical.
- Introduce additional infrastructure only when supported by concrete requirements.

## 5. Technology Stack

Planned technologies:

- Backend: Python 3.12, FastAPI
- Data validation: Pydantic
- Database: PostgreSQL
- ORM: SQLAlchemy
- Database migrations: Alembic
- Frontend: Next.js, React, TypeScript
- Testing: Pytest, Vitest
- Infrastructure: Docker Compose
- CI/CD: GitHub Actions
- Python dependency management: uv

Redis, Celery, vector databases, and additional AI frameworks are deferred until explicitly required.

Do not introduce new dependencies without explaining their purpose and obtaining approval.

## 6. Data Architecture

Use three logical data layers:

- Bronze: Original and immutable source data.
- Silver: Parsed, normalized, and validated data.
- Gold: Trusted data approved for downstream consumption.

Preserve original data and maintain transformation traceability.

Distinguish data validation, entity resolution, and business reconciliation.

Use partial-success batch processing by default while respecting transaction boundaries and cross-record consistency requirements.

## 7. AI Governance

AI must assist the system rather than control it.

- Treat AI-generated outputs as untrusted proposals.
- Validate AI outputs against explicit schemas and business rules.
- Require human approval for AI-generated business data in the MVP.
- Never allow AI outputs to directly overwrite trusted records.
- Preserve relevant evidence and transformation history.
- Keep AI providers replaceable.
- Never fabricate evaluation results.

## 8. Code Quality

- Prefer readable, explicit, maintainable code.
- Use appropriate type annotations.
- Use meaningful names.
- Keep functions and modules focused.
- Handle expected failures explicitly.
- Avoid silent error handling.
- Do not duplicate business logic.
- Explain non-obvious design decisions.
- Follow existing project conventions.

## 9. Testing

Core business logic must be covered by automated tests.

Prioritize:

- Normalization
- Data validation
- Entity resolution
- Business reconciliation
- Invalid input handling
- Duplicate records
- AI output validation
- Human approval workflows
- Data lineage

Do not claim that tests pass unless they have actually been executed.

## 10. Security and Privacy

- Never commit secrets, credentials, or API keys.
- Use environment variables for sensitive configuration.
- Use synthetic or publicly available logistics data.
- Treat uploaded files and external content as untrusted input.
- Validate file types, sizes, and content.
- Avoid destructive commands without explicit approval.
- Do not send sensitive data to external AI providers without authorization.

## 11. Git and Documentation

- Keep changes small and reviewable.
- Do not commit or push changes without explicit approval.
- Do not rewrite Git history without explicit approval.
- Maintain accurate documentation.
- Record significant architectural decisions in docs/adr/.
- Keep documentation consistent with implemented functionality.
- Write code, comments, documentation, and commit messages in English.

## 12. Learning Mode

For significant implementation tasks:

- Explain the problem before presenting the solution.
- Explain why the proposed approach was selected.
- Identify important alternatives and trade-offs.
- Highlight core code that the project owner should understand.
- Provide verification steps.
- Distinguish implemented features from planned features.

Do not generate the entire application in a single task.

Prefer incremental implementation with clear acceptance criteria and review checkpoints.