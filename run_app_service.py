"""Entry point for the TravelOS-App Windows service (see NSSM config).
Runs the combined app without --reload, since a persistent service should not
restart itself on every file edit like a dev server does.
"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)
