FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .

ENV BOOTH_MCP_HOST=0.0.0.0 \
    BOOTH_MCP_PORT=8002
EXPOSE 8002
CMD ["booth-lens-mcp"]
