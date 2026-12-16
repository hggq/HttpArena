package main

import (
	"context"
	"log"
	"os/signal"
	"syscall"

	fib "github.com/lesismal/fib"
	"github.com/lesismal/fib/websocket"
)

// fib's websocket package is a connection handler of its own: it answers the
// upgrade on the engine's connections and then parses frames off the same read
// buffer the event loop filled, so a message is echoed on the loop that read it
// without a goroutine per connection. A request to /ws that is not an upgrade gets
// 400, and a handshake for another path gets 404.
func run(ctx context.Context) error {
	config := websocket.DefaultConfig()
	config.Path = "/ws"
	config.MaxMessageBytes = 64 << 10
	config.HTTP.MaxHeaderBytes = 16 << 10
	config.MaxWriteQueueBytes = 64 << 10
	handler := websocket.NewHandlerWithConfig(config, websocket.HandlerFuncs{
		// A message arrives whole, reassembled from its frames, and is valid
		// only during the call; WriteMessage copies it into the send queue.
		Message: func(c *websocket.Connection, opcode websocket.Opcode, data []byte) {
			if err := c.WriteMessage(opcode, data); err != nil {
				c.Close(websocket.CloseInternalError, "write failed")
			}
		},
	})

	engineConfig := fib.DefaultConfig()
	engineConfig.MaxPendingBytes = 256 << 20
	engineConfig.MaxWriteQueueBytes = 64 << 10
	engine, err := fib.New(engineConfig, fib.Binding{Addr: ":8080", Handler: handler})
	if err != nil {
		return err
	}
	go func() {
		<-ctx.Done()
		engine.Stop()
	}()
	return engine.Run()
}

// main serves the entry from this one process: run binds :8080 on one engine
// sized to the container's CPUs. SIGINT and SIGTERM cancel the context that
// stops the engine, the signal pair fib's prefork package handled for its
// children.
func main() {
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	if err := run(ctx); err != nil {
		log.Fatalf("fib: %v", err)
	}
}
