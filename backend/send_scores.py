"""Send earlier evaluations' scores to Langfuse: uv run --env-file .env -m
backend.send_scores 3 4"""

import sys

from backend.evaluations import send_scores

if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(f"Evaluation {arg}: {send_scores(int(arg))} claims scored in Langfuse")
