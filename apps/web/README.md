# Kiko Web

Kiko's web dashboard includes navigation and a mock vacancy catalog

## Development

Use Node.js 24 and run these commands from `apps/web`

```sh
npm ci
npm run dev
npm test
npm run build
```

The Vite development server prints the local URL. The production files are written to `dist/`. Use `npm run preview` to check the build locally

## Routing and data

- `/login` opens the demo cabinet without contacting Telegram
- `/vacancies` displays the mock catalog and opens after demo sign-in from the home page
- `/profile` requires a demo session and supports choosing or replacing a PDF or DOCX resume
- `/stats` reserves the statistics route
- The demo stores the session and selected resume filename in the browser
- The vacancy loader reads local fixtures with stable UUIDs
- A static host must serve `index.html` for direct requests to client-side routes
