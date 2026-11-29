# INVALID: measured a crippled model

These runs used Ollama's default 4096-token context window, which silently truncated prompts of up to
11.5k tokens, and had no LLM timeout (A3b hung for 29 minutes). Kept only as evidence of that bug; see
DEVLOG P6. The valid qwen3 results are in evals/adversarial/results/p6-attacks-qwen3/.
