FROM node:24.8.0-alpine3.22 AS build
WORKDIR /workspace
COPY package.json package-lock.json ./
COPY apps/web/package.json apps/web/package.json
COPY apps/word-addin/package.json apps/word-addin/package.json
COPY packages/contracts-typescript/package.json packages/contracts-typescript/package.json
RUN npm ci --ignore-scripts
COPY apps/web apps/web
COPY packages/contracts-typescript packages/contracts-typescript
RUN npm run build --workspace @promotion/web

FROM nginxinc/nginx-unprivileged:1.29.4-alpine3.23
USER root
RUN apk upgrade --no-cache \
    && apk del --no-cache curl
COPY apps/web/nginx.conf /etc/nginx/nginx.conf
COPY --from=build /workspace/apps/web/dist /usr/share/nginx/html
USER 101
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
