import os

# Removing GEMINI_API_KEY also guarantees the suite never calls an external LLM.
# Tests must not depend on the developer's shell environment.
for name in ("API_KEY", "GEMINI_API_KEY", "CORS_ORIGINS", "MAX_UPLOAD_MB", "RATE_LIMIT_PER_MIN"):
    os.environ.pop(name, None)

# Keep the background recovery worker out of the normal test run.
os.environ["JOB_WORKER_ENABLED"] = "false"
# Legacy API tests upload placeholder bytes; signature checks are unit-tested
# in test_security.py (which enables them explicitly).
os.environ["STRICT_FILE_SIGNATURES"] = "false"
