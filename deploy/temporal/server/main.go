// Command temporal-server is Temporal's server (`go.temporal.io/server`, the version in go.mod) built with fact's
// authorizer (authorizer.go), the one change the stock image cannot make from config (`docs/spec/19-cloud.md`,
// Temporal on Railway). Everything else comes from the config file: the JWT claim mapper and its JWKS, TLS, storage.
// `TEMPORAL_RUNNER_WORKFLOWS=true` lets a worker JWT of a project's namespace run its workflow tasks and control
// activities too (off by default: the control worker still runs every project's workflows).
//
//	temporal-server --config-file /etc/temporal/config.yaml --service frontend --service history ...
package main

import (
	"flag"
	"fmt"
	"os"
	"strings"

	"go.temporal.io/server/common/authorization"
	"go.temporal.io/server/common/config"
	"go.temporal.io/server/common/log"
	_ "go.temporal.io/server/common/persistence/sql/sqlplugin/postgresql" // the Railway database
	_ "go.temporal.io/server/common/persistence/sql/sqlplugin/sqlite"     // DB=sqlite, to try the config on a PC
	"go.temporal.io/server/temporal"
)

type services []string

func (s *services) String() string     { return strings.Join(*s, ",") }
func (s *services) Set(v string) error { *s = append(*s, v); return nil }

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "temporal-server:", err)
		os.Exit(1)
	}
}

func run() error {
	configFile := flag.String("config-file", "/etc/temporal/config.yaml", "the server config (a Go template)")
	var svcs services
	flag.Var(&svcs, "service", "a service to start (repeatable; default: all of them)")
	flag.Parse()
	if len(svcs) == 0 {
		svcs = services{"frontend", "internal-frontend", "history", "matching", "worker"}
	}
	cfg, err := config.Load(config.WithConfigFile(*configFile))
	if err != nil {
		return fmt.Errorf("loading %s: %w", *configFile, err)
	}
	if !strings.EqualFold(cfg.Global.Authorization.Authorizer, "default") {
		return fmt.Errorf("global.authorization.authorizer must be default (fact's authorizer extends it)")
	}
	logger := log.NewZapLogger(log.BuildZapLogger(cfg.Log))
	claimMapper, err := authorization.GetClaimMapperFromConfig(&cfg.Global.Authorization, logger)
	if err != nil {
		return fmt.Errorf("claim mapper: %w", err)
	}
	server, err := temporal.NewServer(
		temporal.ForServices(svcs),
		temporal.WithConfig(cfg),
		temporal.WithLogger(logger),
		temporal.InterruptOn(temporal.InterruptCh()),
		temporal.WithAuthorizer(newFactAuthorizer(runnerWorkflows())),
		temporal.WithClaimMapper(func(*config.Config) authorization.ClaimMapper { return claimMapper }),
	)
	if err != nil {
		return fmt.Errorf("creating the server: %w", err)
	}
	return server.Start()
}

// runnerWorkflows reads `TEMPORAL_RUNNER_WORKFLOWS`: whether a project's runners run its workflows (`true`), so a worker
// JWT of its namespace may poll and complete its workflow tasks and its control queue.
func runnerWorkflows() bool {
	return strings.EqualFold(strings.TrimSpace(os.Getenv("TEMPORAL_RUNNER_WORKFLOWS")), "true")
}
