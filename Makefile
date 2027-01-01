.PHONY: prepare setup images dev-up dev-down broker smoke test test-security test-concurrency report sbom
prepare: setup images

setup:
	@scripts/run setup

images:
	docker compose build gateway ingress

dev-up: prepare
	docker compose up -d --no-build --wait --wait-timeout 45
	@scripts/run -m dmz.smoke

dev-down:
	docker compose down --volumes --timeout 22

broker:
	@scripts/run -m dmz.broker

smoke:
	@scripts/run -m dmz.smoke

test:
	@scripts/test

test-security:
	@scripts/test tests/test_policy.py tests/test_pinning.py tests/test_integration.py tests/test_worker.py tests/test_opencode.py tests/test_content.py tests/test_identity.py tests/test_lifecycle.py

test-concurrency:
	@scripts/test tests/test_worker.py tests/test_concurrency.py

report:
	@DMZ_REPORT_PATH="$(CURDIR)/eval/baseline.json" scripts/test tests/test_concurrency.py
	@cat eval/baseline.json

sbom:
	@scripts/sbom

.PHONY: image-audit
image-audit:
	@scripts/image-audit

.PHONY: research-images research-broker research-test research-report
research-images: search-image provider
	@scripts/build-research

research-broker:
	@scripts/run -m research.broker

research-test:
	@DMZ_RESEARCH_TEST=1 scripts/test tests/test_research*.py

research-report:
	@DMZ_RESEARCH_TEST=1 DMZ_RESEARCH_REPORT="$(CURDIR)/eval/research.json" scripts/test tests/test_research_integration.py -k benchmark

.PHONY: research-up research-demo research-stack
research-stack:
	@docker compose up -d --no-build --pull never --wait --wait-timeout 45

research-up: research-stack
	@scripts/research

research-demo: research-stack
	@scripts/research --demo 'transaction validation'

.PHONY: search-image
search-image:
	docker build --platform linux/arm64 --network=none -f docker/Search.Dockerfile -t dmz-searx:public .

.PHONY: provider
provider:
	@scripts/build-provider
