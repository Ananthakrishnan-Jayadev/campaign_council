"""Main entry point for the fake stream server."""

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "shared.fake_stream:app",
        host="0.0.0.0",
        port=8000,
        reload=True
    )
