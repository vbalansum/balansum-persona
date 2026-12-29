FROM node:24-bookworm-slim AS test
WORKDIR /app
COPY .env.example deploy.js setup.js package.json server.js preview.js backup.js ./
COPY lib ./lib
COPY public ./public
COPY test ./test
RUN node --test test/*.test.js

FROM node:24-bookworm-slim
WORKDIR /app
RUN mkdir data private && chown node:node data
COPY --from=test /app/lib ./lib
COPY --from=test /app/public ./public
COPY --from=test /app/package.json /app/server.js /app/backup.js ./
ENV HOST=0.0.0.0 PORT=4173
USER node
EXPOSE 4173
HEALTHCHECK --interval=30s --timeout=4s --retries=3 CMD ["node","-e","fetch('http://127.0.0.1:4173/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
CMD ["node","server.js"]
