# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS build
WORKDIR /app
RUN npm install --global pnpm@11.25.0
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
ENV VITE_API_BASE_URL=/api/v1 VITE_API_MODE=live
RUN pnpm run generate:api && pnpm run build

FROM nginxinc/nginx-unprivileged:stable-alpine AS runtime
COPY docker/default.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist/ /usr/share/nginx/html/
EXPOSE 8080
ENTRYPOINT ["nginx", "-g", "daemon off;"]
