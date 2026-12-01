import argparse

from calls.http_api import GuideRequestHandler, create_server


class LocalGuideHandler(GuideRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self._send(200, {"status": "ready"})
        else:
            self._reject(404, "unknown_operation")


def main():
    parser = argparse.ArgumentParser(description="Run the local telephone guide API")
    parser.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--database", required=True)
    args = parser.parse_args()
    with create_server(args.database, args.port) as server:
        server.RequestHandlerClass = LocalGuideHandler
        server.serve_forever()


if __name__ == "__main__":
    main()
