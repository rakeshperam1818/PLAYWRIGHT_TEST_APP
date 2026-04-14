# Playwright Test Hub

A production-ready web application for automated UI and API testing powered by Playwright, FastAPI, and Docker.

## Features

- **UI Testing** with live browser view streamed in real-time
- **API Testing** with Postman-like interface, chaining, and assertions
- **Auto Selector Detection** - crawls pages to detect CSS selectors, XPaths, and element metadata
- **E2E Test Runner** with step-by-step execution and screenshot capture
- **HTML Report Generation** with embedded screenshots and detailed results
- **Configurable** - test any URL, no hardcoded targets

## Quick Start

### Docker (Recommended)

```bash
docker-compose up --build
```

Open http://localhost:8000 in your browser.

### Local Development

```bash
cd playwright-test-hub
pip install -r requirements.txt
playwright install chromium
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## Architecture

- **Backend**: FastAPI + Python 3.12
- **Browser Automation**: Playwright (Chromium)
- **Live Browser Streaming**: WebSocket + CDP Screencast
- **Frontend**: Jinja2 templates + Tailwind CSS + Vanilla JS
- **API Client**: httpx (async)
- **Reports**: Standalone HTML with embedded screenshots

## Pages

| Route | Description |
|-------|-------------|
| `/` | Dashboard with stats and recent runs |
| `/ui` | UI testing with live browser and selector detection |
| `/api` | API testing with request builder and chaining |
| `/reports` | View and download test reports |

## API Endpoints (for CI Integration)

```
POST /api/v1/run        - Run UI test suite programmatically
POST /api/v1/api-test   - Run API test chain programmatically
GET  /api/v1/reports     - List all reports
GET  /api/v1/reports/{id} - Get specific report
```
