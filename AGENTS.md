# Python
- use uv to manage dependencies
- if dependencies change, run `uv update` and export to requirements.txt
- Use Python 3.13.x as the base version
- The taskchampion-py package is Rust-based. Ensure thread safety of Python code interacting with it.

# Web Interactivity
- Prefer HTMX when possible to provide interactive elements
- If HTMX cannot achieve the desired interactivity on its own, pair it with vanilla JavaScript