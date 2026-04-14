import os


class Settings:
    APP_TITLE: str = "Playwright Test Hub"
    APP_VERSION: str = "1.0.0"
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))
    DEFAULT_VIEWPORT_WIDTH: int = int(os.getenv("DEFAULT_VIEWPORT_WIDTH", "1280"))
    DEFAULT_VIEWPORT_HEIGHT: int = int(os.getenv("DEFAULT_VIEWPORT_HEIGHT", "720"))
    REPORTS_DIR: str = os.getenv("REPORTS_DIR", "reports")
    HEADLESS: bool = os.getenv("HEADLESS", "false").lower() == "true"
    DATA_DIR: str = os.getenv("DATA_DIR", "data")
    AWS_DEFAULT_REGION: str = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
    AWS_BEDROCK_MODEL_ID: str = os.getenv(
        "AWS_BEDROCK_MODEL_ID", "anthropic.claude-3-5-sonnet-20241022-v2:0"
    )

    # PR autonomous run hardening
    PR_STRICT_SCAN_HTTP_FAILURES: bool = os.getenv("PR_STRICT_SCAN_HTTP_FAILURES", "true").lower() == "true"
    PR_ALLOWED_SCAN_WARNING_PATTERNS: str = os.getenv("PR_ALLOWED_SCAN_WARNING_PATTERNS", "")
    PR_ENABLE_UI_ERROR_GUARD: bool = os.getenv("PR_ENABLE_UI_ERROR_GUARD", "true").lower() == "true"
    PR_UI_ERROR_SELECTORS: str = os.getenv(
        "PR_UI_ERROR_SELECTORS",
        "[role='alert'], .alert-danger, .error, .toast-error, .notification-error, .ant-message-error",
    )
    PR_UI_ERROR_PATTERNS: str = os.getenv(
        "PR_UI_ERROR_PATTERNS",
        "error,exception,failed,not found,unable to",
    )
    PR_FAIL_ON_CONSOLE_ERRORS: bool = os.getenv("PR_FAIL_ON_CONSOLE_ERRORS", "true").lower() == "true"
    PR_FAIL_ON_PAGE_ERRORS: bool = os.getenv("PR_FAIL_ON_PAGE_ERRORS", "true").lower() == "true"
    PR_FAIL_ON_NETWORK_ERRORS: bool = os.getenv("PR_FAIL_ON_NETWORK_ERRORS", "true").lower() == "true"
    PR_NETWORK_ERROR_STATUS_THRESHOLD: int = int(os.getenv("PR_NETWORK_ERROR_STATUS_THRESHOLD", "500"))
    PR_FLAKY_STEP_MS: int = int(os.getenv("PR_FLAKY_STEP_MS", "8000"))
    PR_MAX_FLAKY_STEPS: int = int(os.getenv("PR_MAX_FLAKY_STEPS", "1"))

    # Required inputs for autonomous/no-human PR runs
    PR_AUTONOMOUS_AUTH_MODE: str = os.getenv("PR_AUTONOMOUS_AUTH_MODE", "")
    PR_AUTONOMOUS_ENV_MAP_JSON: str = os.getenv("PR_AUTONOMOUS_ENV_MAP_JSON", "")
    PR_AUTONOMOUS_SEED_DATA_JSON: str = os.getenv("PR_AUTONOMOUS_SEED_DATA_JSON", "")
    PR_ALLOWED_ROUTE_EXCEPTIONS: str = os.getenv("PR_ALLOWED_ROUTE_EXCEPTIONS", "")
    PR_ROLE_PARITY_PAIRS_JSON: str = os.getenv("PR_ROLE_PARITY_PAIRS_JSON", "")
    PR_FAIL_ON_MISSING_INPUTS: bool = os.getenv("PR_FAIL_ON_MISSING_INPUTS", "false").lower() == "true"
    PR_REQUIRE_ROLE_PARITY: bool = os.getenv("PR_REQUIRE_ROLE_PARITY", "false").lower() == "true"

    # SharePoint / Microsoft Graph
    AZURE_TENANT_ID: str = os.getenv("AZURE_TENANT_ID", "")
    AZURE_CLIENT_ID: str = os.getenv("AZURE_CLIENT_ID", "")
    AZURE_CLIENT_SECRET: str = os.getenv("AZURE_CLIENT_SECRET", "")
    SHAREPOINT_SITE_ID: str = os.getenv("SHAREPOINT_SITE_ID", "")
    RELEASE_NOTES_CONFIG: str = os.getenv("RELEASE_NOTES_CONFIG", "")


settings = Settings()
