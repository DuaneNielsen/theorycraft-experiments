package harness

import (
	"bytes"
	"context"
	_ "embed"
	"flag"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"text/template"
	"time"

	"github.com/prometheus/common/model"
	"github.com/prometheus/compliance/promql"
	"github.com/prometheus/compliance/promql/config"
)

//go:embed extended_queries.yml
var rawExtendedQueries []byte

var (
	flagBin                    = flag.String("bin", "", "Path to candidate promql-server binary")
	flagOracle                 = flag.Bool("oracle", false, "Run compliance suite against official prometheus binary")
	flagPrometheusBin          = flag.String("prometheus-bin", "", "Path to official prometheus reference binary")
	flagScrapeIntervalMs       = flag.Int("scrape-interval-ms", 15, "Scrape interval in milliseconds for fast replay")
	flagIncludeNativeHistogram = flag.Bool("include-native-histograms", false, "Include Prometheus 3.x native histogram queries (requires protobuf scraping)")
)

const classicScrapeConfigTemplate = `
global:
  scrape_interval: {{.ScrapeInterval}}

scrape_configs:
  - job_name: "{{.ScrapeTargetJobName}}"
    scrape_interval: {{.ScrapeInterval}}
    honor_labels: true
    honor_timestamps: true
    scrape_protocols:
      - OpenMetricsText1.0.0
      - PrometheusText0.0.4
    static_configs:
      - targets: ["{{.ScrapeTargetHostPort}}"]
`

var classicScrapeConfigTmpl = template.Must(template.New("classic-config").Parse(classicScrapeConfigTemplate))

type prometheusTarget struct {
	name   string
	binary string
}

func (p prometheusTarget) Name() string {
	if p.name != "" {
		return p.name
	}
	return "prometheus"
}

func (p prometheusTarget) Run(ctx context.Context, opts promql.Options) error {
	var buf bytes.Buffer
	if err := classicScrapeConfigTmpl.Execute(&buf, struct {
		ScrapeTargetJobName  string
		ScrapeTargetHostPort string
		ScrapeInterval       string
	}{
		ScrapeTargetJobName:  opts.ScrapeTargetJobName,
		ScrapeTargetHostPort: opts.ScrapeTargetHostPort,
		ScrapeInterval:       model.Duration(opts.ScrapeInterval).String(),
	}); err != nil {
		return fmt.Errorf("failed to execute prometheus config template: %w", err)
	}

	dir, err := os.MkdirTemp("", "promql-ref-*")
	if err != nil {
		return err
	}
	defer os.RemoveAll(dir)

	configFile := filepath.Join(dir, "prometheus.yml")
	if err := os.WriteFile(configFile, buf.Bytes(), 0o600); err != nil {
		return err
	}

	return promql.RunCommand(ctx, ".", nil,
		p.binary,
		"--enable-feature=promql-experimental-functions",
		fmt.Sprintf("--web.listen-address=%s", opts.QueryHostPort),
		fmt.Sprintf("--storage.tsdb.path=%s", filepath.Join(dir, "data")),
		fmt.Sprintf("--config.file=%s", configFile),
	)
}

type binaryTarget struct {
	name   string
	binary string
}

func (b binaryTarget) Name() string {
	if b.name != "" {
		return b.name
	}
	return "candidate"
}

func (b binaryTarget) Run(ctx context.Context, opts promql.Options) error {
	host, port, err := net.SplitHostPort(opts.QueryHostPort)
	if err != nil {
		return fmt.Errorf("invalid QueryHostPort %q: %w", opts.QueryHostPort, err)
	}
	scrapeURL := fmt.Sprintf("http://%s/metrics", opts.ScrapeTargetHostPort)
	intervalMs := opts.ScrapeInterval.Milliseconds()
	if intervalMs <= 0 {
		intervalMs = 15
	}

	extraEnv := []string{
		fmt.Sprintf("HOST=%s", host),
		fmt.Sprintf("PORT=%s", port),
		fmt.Sprintf("PROMQL_HOST=%s", host),
		fmt.Sprintf("PROMQL_PORT=%s", port),
		fmt.Sprintf("PROMQL_SCRAPE_URL=%s", scrapeURL),
		fmt.Sprintf("PROMQL_SCRAPE_INTERVAL_MS=%d", intervalMs),
		fmt.Sprintf("PROMQL_SCRAPE_JOB=%s", opts.ScrapeTargetJobName),
	}

	dir, err := os.MkdirTemp("", "promql-sut-*")
	if err != nil {
		return err
	}
	defer os.RemoveAll(dir)

	return promql.RunCommand(ctx, dir, extraEnv, b.binary)
}

func resolvePrometheusBinary() (string, error) {
	if *flagPrometheusBin != "" {
		return *flagPrometheusBin, nil
	}
	if env := os.Getenv("PROMETHEUS_COMPLIANCE_PROMQL_BINARY"); env != "" {
		return env, nil
	}
	p, err := exec.LookPath("prometheus")
	if err != nil {
		return "", fmt.Errorf("prometheus binary not found in PATH and -prometheus-bin not set: %w", err)
	}
	return p, nil
}

func extendedTestCases() []*config.TestCase {
	cfg, err := config.Load(rawExtendedQueries)
	if err != nil {
		panic(fmt.Sprintf("failed to load embedded extended_queries.yml: %v", err))
	}
	return cfg.TestCases
}

func selectTestCases(includeNativeHistograms bool) []*config.TestCase {
	all := promql.ComplianceTests()
	ext := extendedTestCases()
	filtered := make([]*config.TestCase, 0, len(all)+len(ext))
	for _, tc := range all {
		if !includeNativeHistograms && strings.Contains(tc.Query, "demo_api_request_duration_native_seconds") {
			continue
		}
		filtered = append(filtered, tc)
	}
	filtered = append(filtered, ext...)
	return filtered
}

func TestPromQLCompliance(t *testing.T) {
	promBin, err := resolvePrometheusBinary()
	if err != nil {
		t.Fatalf("resolve prometheus reference binary: %v", err)
	}

	ref := prometheusTarget{name: "reference-prometheus", binary: promBin}

	var target promql.Target
	if *flagOracle {
		target = prometheusTarget{name: "oracle-prometheus", binary: promBin}
	} else {
		if *flagBin == "" {
			t.Fatal("must specify -bin <path> or -oracle")
		}
		target = binaryTarget{name: "candidate", binary: *flagBin}
	}

	tcs := selectTestCases(*flagIncludeNativeHistogram)
	interval := time.Duration(*flagScrapeIntervalMs) * time.Millisecond
	if interval <= 0 {
		interval = 15 * time.Millisecond
	}

	promql.RunTests(t, ref, target, tcs, promql.WithScrapeInterval(interval))
}
