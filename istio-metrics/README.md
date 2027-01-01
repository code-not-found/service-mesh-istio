# Istio Metrics Prometheus Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-metrics/)._

This example shows the metrics that [Istio](https://istio.io/) makes for the calls between your applications, and collects them with [Prometheus](https://prometheus.io/). We make the same calls in both [modes of Istio](https://istio.io/latest/docs/overview/dataplane-modes/), sidecar and ambient, and through a gateway, and look at what the proxies of Istio measure. Last, we show the metrics on a dashboard in [Grafana](https://grafana.com/), which answers three questions: how many calls are there, how many go wrong, and how long do they take?

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`). We deploy them twice, in a namespace with sidecars and in one in ambient mode. In another namespace, `istio-system`, we install Prometheus to collect the metrics of both, and Grafana to show them. We also call `httpbin` from outside the cluster, through a [`Gateway`](https://gateway-api.sigs.k8s.io/reference/api-types/gateway/): the entry point for those calls.

## What You Need

* About 21 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md). If you haven't added an application to the mesh before, start with the [sidecar](../istio-sidecar-hello-world/README.md) or the [ambient](../istio-ambient-hello-world/README.md) hello world example.

## How Does Istio Measure Calls?

The calls in the mesh go through the proxies of Istio, and **those proxies measure them**. The applications don't have to do anything for it. There are four kinds of proxies:

* **Sidecar**: runs next to an application, in the same pod. This is the proxy of sidecar mode.
* **[ztunnel](https://istio.io/latest/docs/ambient/overview/#ztunnel)**: runs once on every node, and is shared by the pods there. This is the proxy of ambient mode.
* **[Waypoint](https://istio.io/latest/docs/ambient/overview/#waypoint-proxies)**: runs in a pod of its own, in ambient mode. You only add one where you need it.
* **Gateway**: runs at the edge of the cluster, for the calls from outside. You can use it with both modes.

The sidecar, the waypoint and the gateway are **the same program**: [Envoy](https://www.envoyproxy.io/), an open source proxy that Istio uses in different places. **ztunnel is not an Envoy**, but a program of its own, made for ambient mode. That matters for the metrics, because Istio has [two sets of them](https://istio.io/latest/docs/reference/config/metrics/#metrics):

* **For HTTP**: the number of requests, how long they take, and the size of the requests and of the responses.
* **For TCP**: the number of connections that were opened and closed, and the bytes that were sent and received.

The calls in this example are HTTP. Envoy reads HTTP, so it makes the HTTP metrics for them. HTTP runs over a TCP connection, but **Envoy doesn't make the TCP metrics as well**: it only does that for traffic that isn't HTTP, such as the calls to a database. ztunnel doesn't read HTTP. It only sees the TCP connection underneath, so it makes the TCP metrics for the same calls.

A proxy only keeps its own numbers, in memory. It offers them as text on port 15020, and **Prometheus comes by to read them**, every 15 seconds in our setup. Prometheus stores what it read, adds up the proxies, and lets you ask questions about it:

```mermaid
flowchart LR
    p["Prometheus"]
    subgraph sidecar["sidecar mode"]
        s["sidecar<br/>(Envoy)"]
    end
    subgraph ambient["ambient mode"]
        z["ztunnel<br/>(not Envoy)"]
        w["waypoint<br/>(Envoy)"]
    end
    subgraph both["both modes"]
        g["gateway<br/>(Envoy)"]
    end
    p -->|reads port 15020| s
    p -->|reads port 15020| z
    p -->|reads port 15020| w
    p -->|reads port 15020| g
```

Reading works the same for every proxy. What differs is what each one measures for our HTTP calls:

| Proxy | Program | What it measures | `reporter` |
| --- | --- | --- | --- |
| **Sidecar** | Envoy | HTTP requests. Both sides measure the same call: the sidecar of the caller, and the one of the application that is called | `source` and `destination` |
| **ztunnel** | Its own, not Envoy | Connections and bytes, but no requests or status codes. Both sides measure here too | `source` and `destination` |
| **Waypoint** | Envoy | HTTP requests, once per call | `waypoint` |
| **Gateway** | Envoy | HTTP requests | `source` |

The `reporter` is a label on every metric, and says which side measured the call. You need it in almost every query: without it, a call between two sidecars counts twice.

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* Gateway API 1.7
* kind 0.33

The example has one file per application, and one per object for the mesh:

```text
istio-metrics
├── images
├── curl.yaml
├── httpbin-gateway.yaml
├── httpbin-http-route.yaml
├── httpbin.yaml
├── waypoint.yaml
└── README.md
```

The applications are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository. Prometheus and Grafana come from the [samples](https://github.com/istio/istio/tree/1.32.2/samples/addons) too.

We first go through the files, and deploy them in [Run it](#run-it). They don't name a namespace: we choose that when we deploy them.

## Istio Setup

This example runs on the cluster of the [local setup example](../istio-local-setup/README.md), so follow that one first. Then check that Istio is running:

```bash
kubectl get pod -n istio-system
```

The output should look like this, with other letters and numbers at the end of the names:

```text
NAME                      READY   STATUS    RESTARTS   AGE
istio-cni-node-9jlq4      1/1     Running   0          45s
istio-cni-node-n2lwl      1/1     Running   0          45s
istio-cni-node-vn2hq      1/1     Running   0          45s
istiod-59cf577bbb-jdthm   1/1     Running   0          44s
ztunnel-4sm2f             1/1     Running   0          8s
ztunnel-mwtzs             1/1     Running   0          8s
ztunnel-sxwk9             1/1     Running   0          8s
```

All pods should be `Running`. The local setup also installed the [Gateway API](https://gateway-api.sigs.k8s.io/), which we need for the gateway and the waypoint. The metrics need no setup: the proxies always make them.

## Define the Provider

The provider is [go-httpbin](https://github.com/mccutchen/go-httpbin), a small web server made for testing HTTP clients. We use it because the caller can choose the answer: `/status/404` answers with a 404, and `/delay/1` takes one second.

```yaml
# Based on Istio's httpbin sample (Apache License 2.0):
# https://github.com/istio/istio/tree/1.32.2/samples/httpbin
apiVersion: v1
kind: ServiceAccount
metadata:
  name: httpbin
---
apiVersion: v1
kind: Service
metadata:
  name: httpbin
  labels:
    app: httpbin
spec:
  ports:
  - name: http
    port: 8000
    targetPort: 8080
  selector:
    app: httpbin
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: httpbin
spec:
  replicas: 1
  selector:
    matchLabels:
      app: httpbin
      version: v1
  template:
    metadata:
      labels:
        app: httpbin
        version: v1
    spec:
      serviceAccountName: httpbin
      containers:
      - name: httpbin
        image: docker.io/mccutchen/go-httpbin:v2.15.0
        ports:
        - containerPort: 8080
```

This is plain Kubernetes: nothing in the file mentions Istio. The `Service` receives calls on port 8000, and passes them on to port 8080 of the pod. The name of the port, `http`, tells Istio [which protocol](https://istio.io/latest/docs/ops/configuration/traffic-management/protocol-selection/) to expect. That matters here, because it decides whether a proxy counts requests or only connections.

## Define the Consumer

The consumer is a pod with the `curl` command in it. It sleeps, so that the pod keeps running and we can make calls from inside it.

```yaml
# Based on Istio's curl sample (Apache License 2.0):
# https://github.com/istio/istio/tree/1.32.2/samples/curl
apiVersion: v1
kind: ServiceAccount
metadata:
  name: curl
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: curl
spec:
  replicas: 1
  selector:
    matchLabels:
      app: curl
  template:
    metadata:
      labels:
        app: curl
    spec:
      terminationGracePeriodSeconds: 0
      serviceAccountName: curl
      containers:
      - name: curl
        image: docker.io/curlimages/curl:8.16.0
        command: ["/bin/sleep", "infinity"]
```

The name of the `Deployment`, `curl`, comes back in the metrics as the `source_workload`: the application that made the call.

## Define the Gateway

A gateway is a proxy at the edge of the cluster, for the calls that come from outside:

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
  name: httpbin-gateway
  annotations:
    networking.istio.io/service-type: ClusterIP
spec:
  gatewayClassName: istio
  listeners:
  - name: http
    port: 80
    protocol: HTTP
```

* **`gatewayClassName: istio`** tells Istio to run a proxy for this `Gateway`. We don't write a `Deployment`: `istiod`, the control plane of Istio, creates it.
* **`networking.istio.io/service-type: ClusterIP`** is for our local cluster. By default, a gateway asks the cloud provider for an address, and `kind` has none to give. We use `kubectl port-forward` to reach it instead.

The [`HTTPRoute`](https://gateway-api.sigs.k8s.io/reference/api-types/httproute/) sends everything that arrives there to `httpbin`:

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: httpbin
spec:
  parentRefs:
  - name: httpbin-gateway
  rules:
  - backendRefs:
    - name: httpbin
      port: 8000
```

## Define the Waypoint

The last file is only for ambient mode. A [waypoint](https://istio.io/latest/docs/ambient/usage/waypoint/) is the proxy that reads HTTP there:

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
  name: waypoint
spec:
  gatewayClassName: istio-waypoint
  listeners:
  - name: mesh
    port: 15008
    protocol: HBONE
```

It is also a `Gateway`, but of the class `istio-waypoint`: this one handles calls inside the mesh. **`HBONE`**, on port 15008, is the [encrypted tunnel](https://istio.io/latest/docs/ambient/architecture/hbone/) between ztunnel and the waypoint.

## How it works

These diagrams show one call to `httpbin`, and who counts it: in sidecar mode, in ambient mode, and through the gateway. The answer goes back the same way.

### Sidecar mode

Both sidecars count the call:

```mermaid
sequenceDiagram
    participant C as curl
    participant P1 as sidecar of curl
    participant P2 as sidecar of httpbin
    participant H as httpbin
    participant M as Prometheus
    C->>P1: GET /status/200
    P1->>P2: encrypted (mutual TLS)
    P2->>H: GET /status/200
    Note over P1: 1 request, reporter="source"
    Note over P2: 1 request, reporter="destination"
    M->>P1: read port 15020
    M->>P2: read port 15020
```

### Ambient mode

With a waypoint, the call is counted as a request in one place only:

```mermaid
sequenceDiagram
    participant C as curl
    participant Z1 as ztunnel<br/>(node of curl)
    participant W as waypoint
    participant Z2 as ztunnel<br/>(node of httpbin)
    participant H as httpbin
    participant M as Prometheus
    C->>Z1: GET /status/200
    Z1->>W: encrypted (mutual TLS)
    W->>Z2: encrypted (mutual TLS)
    Z2->>H: GET /status/200
    Note over Z1,Z2: ztunnel: connections, no requests
    Note over W: 1 request, reporter="waypoint"
    M->>Z1: read port 15020
    M->>W: read port 15020
    M->>Z2: read port 15020
```

### Through the gateway

The gateway takes the place of `curl` and its sidecar. This is the call to `httpbin` in sidecar mode:

```mermaid
sequenceDiagram
    participant C as your computer
    participant G as gateway
    participant P2 as sidecar of httpbin
    participant H as httpbin
    participant M as Prometheus
    C->>G: GET /status/200
    G->>P2: encrypted (mutual TLS)
    P2->>H: GET /status/200
    Note over G: 1 request, reporter="source"
    Note over P2: 1 request, reporter="destination"
    M->>G: read port 15020
    M->>P2: read port 15020
```

In ambient mode, the ztunnel on the node of `httpbin` takes the place of the sidecar, and only counts a connection. By default, the call doesn't go through the waypoint. So only the gateway counts the request.

## Run it

Run the commands in the folder of this example. If you are still in the folder of another example, go there with:

```bash
cd ../istio-metrics
```

### Install Prometheus

Istio has a [sample](https://istio.io/latest/docs/ops/integrations/prometheus/) that installs Prometheus in the namespace `istio-system`:

```bash
kubectl apply -f https://raw.githubusercontent.com/istio/istio/1.32.2/samples/addons/prometheus.yaml
```

Wait until it runs:

```bash
kubectl rollout status -n istio-system deployment/prometheus
```

The last line should say that it is rolled out:

```text
deployment "prometheus" successfully rolled out
```

> [!WARNING]
> This sample is for trying things out. It has no login, and it keeps its data in the pod: when the pod is replaced, the data is gone. It also installs Prometheus next to the control plane of Istio. In production, give it a namespace of its own, such as `monitoring`.

We never tell Prometheus where the proxies are. Istio puts [annotations](https://istio.io/latest/docs/ops/integrations/prometheus/#option-1-metrics-merging) on the pods of its proxies, with the port to read, and Prometheus looks for those. Wait half a minute, so that it had time to read them, and ask which ztunnels it found. `promtool` is the command line tool of Prometheus, and is already in its pod. `up` is a metric that Prometheus makes itself: 1 when it could read the address, and 0 when it couldn't:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (app, instance) (up{app='ztunnel'})"
```

There should be one line for each of our three nodes, with port 15020:

```text
{app="ztunnel", instance="10.244.0.6:15020"} => 1 @[1798816542.65]
{app="ztunnel", instance="10.244.2.3:15020"} => 1 @[1798816542.65]
{app="ztunnel", instance="10.244.1.4:15020"} => 1 @[1798816542.65]
```

The number after the `@` is the time of the answer, in seconds since 1 January 1970.

> [!TIP]
> You don't have to read these numbers in a terminal. At the end, we show them on a dashboard, in [See it in Grafana](#see-it-in-grafana).

### Sidecar: count the requests

Create a namespace for the first half of this example:

```bash
kubectl create namespace metrics-sidecar
```

Add it to the mesh, with a label. Every new pod in this namespace then gets a sidecar:

```bash
kubectl label namespace metrics-sidecar istio-injection=enabled
```

Deploy both applications in it. The `-n` option is short for `--namespace`, and says which namespace a command is for:

```bash
kubectl apply -n metrics-sidecar -f httpbin.yaml -f curl.yaml
```

Wait until both run:

```bash
kubectl wait -n metrics-sidecar --for=condition=Available deployment --all
```

It should print a line for each of them:

```text
deployment.apps/curl condition met
deployment.apps/httpbin condition met
```

Then look at the pods:

```bash
kubectl get pod -n metrics-sidecar
```

Both should show `2/2`: the application and its sidecar:

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-zxn7t       2/2     Running   0          10s
httpbin-66858df76d-kk7wb   2/2     Running   0          10s
```

Now make 30 calls. `curl` can do that by itself: it makes a call for every combination of the values between the brackets. So this is `/status/200`, `/status/404` and `/status/500`, ten times each. The `-s` option hides the progress meter, and `-o /dev/null` throws the answers away. The pod has two containers, and `-c curl` picks the one of the application:

```bash
kubectl exec -n metrics-sidecar deploy/curl -c curl -- curl -s -o /dev/null "http://httpbin:8000/status/{200,404,500}?call=[1-10]"
```

It prints nothing. First we look at the numbers in the proxy itself, before Prometheus is involved. The containers in a pod share their network, so from the `curl` container we can read port 15020 of its sidecar. There are hundreds of lines, and `grep` keeps those of one metric:

```bash
kubectl exec -n metrics-sidecar deploy/curl -c curl -- sh -c "curl -s http://localhost:15020/stats/prometheus | grep ^istio_requests_total"
```

There should be three lines, one for each status code. This is the first one, without most of its labels:

```text
istio_requests_total{reporter="source",source_workload="curl",…,destination_workload="httpbin",…,response_code="200",…} 10
```

This is a **counter**: a number that only goes up, by one for every request. The names between the curly brackets are its [labels](https://istio.io/latest/docs/reference/config/metrics/#labels). For every new combination of labels, the proxy starts a new counter:

* **`source_workload`** and **`destination_workload`** say who called whom.
* **`response_code`** is the status code of the answer.
* **`reporter="source"`** says that this is the side of the caller.
* The number at the end is the number of requests: 10.

Wait half a minute, so that Prometheus had time to come by, and ask it how many requests `httpbin` got:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, response_code) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'})"
```

There should be six lines:

```text
{reporter="destination", response_code="200"} => 10 @[1798816640.245]
{reporter="destination", response_code="404"} => 10 @[1798816640.245]
{reporter="destination", response_code="500"} => 10 @[1798816640.245]
{reporter="source", response_code="200"} => 10 @[1798816640.245]
{reporter="source", response_code="404"} => 10 @[1798816640.245]
{reporter="source", response_code="500"} => 10 @[1798816640.245]
```

We made 30 calls, and see 60: both sidecars counted each of them. So **pick one side**. We use `destination`, the side of the application that is called, because it also counts calls from applications without a sidecar.

### Sidecar: how many, how many errors, how long

These totals only go up, so they don't say how busy `httpbin` is right now. For that, you look at how fast they go up. We need calls that keep coming. This command makes them for three minutes, so use a **second terminal**:

```bash
kubectl exec -n metrics-sidecar deploy/curl -c curl -- timeout 180 sh -c "while true; do curl -s --rate 300/m http://httpbin:8000/status/{200,200,200,200,200,200,200,500,500} http://httpbin:8000/delay/800ms > /dev/null; done"
```

It makes the same ten calls over and over: seven that work, two that get a 500, and one that works but takes 800 milliseconds. `--rate 300/m` is at most 300 calls per minute. At the end, it says `exit code 143`: that is only `timeout`, which stopped it.

Go on in the first terminal. Wait until the calls have been coming for more than a minute, and ask **how many** there are:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum(rate(istio_requests_total{reporter='destination', destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'}[1m]))"
```

[`rate`](https://prometheus.io/docs/prometheus/latest/querying/functions/#rate) is how much a counter went up per second, here over the last minute (`[1m]`). It should be a bit less than four requests per second:

```text
{} => 3.7777777777777772 @[1798816730.463]
```

Then **how many go wrong**. Divide the requests with an error by all requests. `=~'5..'` picks every status code that starts with a 5:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum(rate(istio_requests_total{reporter='destination', destination_service_name='httpbin', destination_service_namespace='metrics-sidecar', response_code=~'5..'}[1m])) / sum(rate(istio_requests_total{reporter='destination', destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'}[1m]))"
```

It should be close to 0.2, so one in five calls:

```text
{} => 0.19999999999999998 @[1798816735.649]
```

A status code in the 400s isn't in there. It means that there is a problem with the request, and a few of them are normal. Use `=~'4..'` to look at those.

Last, **how long they take**. Don't use the average for that. Nine of our ten calls take less than a millisecond, and one takes 800. The average is about 80 milliseconds, and not a single call took that long. Ask for the 95th percentile instead, or **P95**: the time that 95 out of 100 calls stay under:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "histogram_quantile(0.95, sum by (le) (rate(istio_request_duration_milliseconds_bucket{reporter='destination', destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'}[1m])))"
```

It should be around 750 milliseconds, so this number does show the slow calls:

```text
{} => 745.5882352941172 @[1798816740.814]
```

It isn't exactly 800, because the proxy doesn't keep the time of every call. It only counts how many calls stay under certain limits, such as 500 and 1000 milliseconds. [`histogram_quantile`](https://prometheus.io/docs/prometheus/latest/querying/functions/#histogram_quantile) makes an estimate from those.

Two more metrics work in the same way: `istio_request_bytes` has the size of the requests, and `istio_response_bytes` that of the responses.

You don't have to write these queries yourself every time. At the end, [Grafana](#see-it-in-grafana) runs such queries for us, and shows the answers on one page.

### Sidecar: through the gateway

Now a call from outside the cluster. Create the gateway and its route:

```bash
kubectl apply -n metrics-sidecar -f httpbin-gateway.yaml -f httpbin-http-route.yaml
```

Wait until the gateway is ready:

```bash
kubectl wait -n metrics-sidecar --for=condition=Programmed gateway/httpbin-gateway
```

It should say that the condition is met:

```text
gateway.gateway.networking.k8s.io/httpbin-gateway condition met
```

Make the gateway available on port 8080 of your computer. This command keeps running, so use a **second terminal**:

```bash
kubectl port-forward -n metrics-sidecar service/httpbin-gateway-istio 8080:80
```

Then make ten calls from the first terminal, on Linux or macOS with:

```bash
curl -s -o /dev/null "http://localhost:8080/status/200?call=[1-10]"
```

On Windows:

```shell
curl.exe -s -o NUL "http://localhost:8080/status/200?call=[1-10]"
```

Wait half a minute, and ask who called `httpbin`:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, source_workload) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-sidecar', source_workload='httpbin-gateway-istio'})"
```

The gateway is a caller like any other, and both sides counted the ten calls:

```text
{reporter="destination", source_workload="httpbin-gateway-istio"} => 10 @[1798816821.519]
{reporter="source", source_workload="httpbin-gateway-istio"} => 10 @[1798816821.519]
```

Stop the `port-forward` with Ctrl+C.

### Ambient: with ztunnel

For the second half, create another namespace, and add it to the mesh in ambient mode:

```bash
kubectl create namespace metrics-ambient
```

The label is a different one than for sidecars:

```bash
kubectl label namespace metrics-ambient istio.io/dataplane-mode=ambient
```

Deploy the same two applications:

```bash
kubectl apply -n metrics-ambient -f httpbin.yaml -f curl.yaml
```

Wait until both run:

```bash
kubectl wait -n metrics-ambient --for=condition=Available deployment --all
```

It should print a line for each of them:

```text
deployment.apps/curl condition met
deployment.apps/httpbin condition met
```

Make the same 30 calls:

```bash
kubectl exec -n metrics-ambient deploy/curl -- curl -s -o /dev/null "http://httpbin:8000/status/{200,404,500}?call=[1-10]"
```

Wait half a minute, and ask for the requests:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, response_code) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-ambient'})"
```

The answer should be empty, although the namespace is in the mesh. ztunnel doesn't read HTTP, so it doesn't know what a request is. It does count connections:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, source_workload, destination_workload) (istio_tcp_connections_opened_total{destination_service_name='httpbin', destination_service_namespace='metrics-ambient'})"
```

Both sides should have counted **one**:

```text
{destination_workload="httpbin", reporter="destination", source_workload="curl"} => 1 @[1798816912.852]
{destination_workload="httpbin", reporter="source", source_workload="curl"} => 1 @[1798816912.852]
```

That is not a mistake. `curl` opened one connection to `httpbin`, and sent all 30 calls over it, one after the other. Many applications [reuse connections](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Connection_management_in_HTTP_1.x) like this, because opening a new one for every call takes time. ztunnel sees the connection, but not the calls inside it.

If you see more than one, you probably ran this example before on the same cluster. ztunnel isn't part of our namespace, so it keeps counting when we delete that.

Make one more call. This is a new `curl` command, so it opens a connection of its own:

```bash
kubectl exec -n metrics-ambient deploy/curl -- curl -s -o /dev/null "http://httpbin:8000/status/200"
```

Wait half a minute, and ask for the connections again:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, source_workload, destination_workload) (istio_tcp_connections_opened_total{destination_service_name='httpbin', destination_service_namespace='metrics-ambient'})"
```

Now there should be two:

```text
{destination_workload="httpbin", reporter="destination", source_workload="curl"} => 2 @[1798816978.211]
{destination_workload="httpbin", reporter="source", source_workload="curl"} => 2 @[1798816978.211]
```

That is two connections for 31 calls. So these numbers tell you who talks to whom, but not how many calls there are, or how many go wrong.

### Ambient: with a waypoint

To count requests, we need a proxy that reads them. Create the waypoint:

```bash
kubectl apply -n metrics-ambient -f waypoint.yaml
```

Wait until it runs:

```bash
kubectl rollout status -n metrics-ambient deployment/waypoint
```

The last line should say that it is rolled out:

```text
deployment "waypoint" successfully rolled out
```

The waypoint runs now, but no calls go through it yet. Send the calls to `httpbin` through the waypoint, with a label on the `Service`:

```bash
kubectl label -n metrics-ambient service httpbin istio.io/use-waypoint=waypoint
```

Make the same 30 calls once more:

```bash
kubectl exec -n metrics-ambient deploy/curl -- curl -s -o /dev/null "http://httpbin:8000/status/{200,404,500}?call=[1-10]"
```

Wait half a minute, and ask for the requests again:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, response_code) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-ambient'})"
```

Now they are there, and each call is counted once:

```text
{reporter="waypoint", response_code="200"} => 10 @[1798817114.005]
{reporter="waypoint", response_code="404"} => 10 @[1798817114.005]
{reporter="waypoint", response_code="500"} => 10 @[1798817114.005]
```

The metric is the same as with sidecars, so the same query works here too. Only the reporter is different: `waypoint`.

> [!WARNING]
> A query or dashboard that only asks for `reporter='destination'` shows no requests for an application in ambient mode. You don't get an error, only an empty graph. Use `reporter=~'destination|waypoint'` to cover both modes.

### Ambient: through the gateway

Add the same gateway and route here:

```bash
kubectl apply -n metrics-ambient -f httpbin-gateway.yaml -f httpbin-http-route.yaml
```

Wait until the gateway is ready:

```bash
kubectl wait -n metrics-ambient --for=condition=Programmed gateway/httpbin-gateway
```

It should say that the condition is met:

```text
gateway.gateway.networking.k8s.io/httpbin-gateway condition met
```

Make this one available in the second terminal:

```bash
kubectl port-forward -n metrics-ambient service/httpbin-gateway-istio 8080:80
```

Then make ten calls from the first terminal, on Linux or macOS with:

```bash
curl -s -o /dev/null "http://localhost:8080/status/200?call=[1-10]"
```

On Windows:

```shell
curl.exe -s -o NUL "http://localhost:8080/status/200?call=[1-10]"
```

Wait half a minute, and ask who counted them:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, source_workload) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-ambient', source_workload='httpbin-gateway-istio'})"
```

Only the gateway should have:

```text
{reporter="source", source_workload="httpbin-gateway-istio"} => 10 @[1798817194.78]
```

The waypoint is missing, because calls from a gateway [skip it by default](https://istio.io/latest/docs/ambient/usage/waypoint/#ingress-and-waypoints). For the metrics that is fine, as the gateway already counts these requests. But `reporter=~'destination|waypoint'` doesn't have them: use `reporter='source'` for calls from a gateway.

> [!NOTE]
> Does the waypoint also have rules to enforce, such as who may call which path? Then calls from outside skip those rules too. Set the label `istio.io/ingress-use-waypoint=true` on the `Service` to send them through the waypoint. Both proxies then count each request, so pick one `reporter` here too.

Stop the `port-forward` with Ctrl+C.

### See it in Grafana

So far we read the numbers in a terminal. [Grafana](https://grafana.com/) shows them on a page, and keeps them up to date. Istio has a [sample](https://istio.io/latest/docs/ops/integrations/grafana/) that installs it with ready-made dashboards, which get their numbers from our Prometheus:

```bash
kubectl apply -f https://raw.githubusercontent.com/istio/istio/1.32.2/samples/addons/grafana.yaml
```

Wait until it runs:

```bash
kubectl rollout status -n istio-system deployment/grafana
```

The last line should say that it is rolled out:

```text
deployment "grafana" successfully rolled out
```

> [!WARNING]
> This sample is for trying things out too. It has no login: everyone who can open it is an administrator.

A dashboard needs calls that keep coming. In the second terminal, make five calls per second in the sidecar namespace, for four minutes. `/unstable` answers with a 500 for some of them, here one in five:

```bash
kubectl exec -n metrics-sidecar deploy/curl -c curl -- curl -s -o /dev/null --rate 300/m "http://httpbin:8000/unstable?failure_rate=0.2&call=[1-1200]"
```

Open a **third terminal**, and do the same in the ambient one:

```bash
kubectl exec -n metrics-ambient deploy/curl -- curl -s -o /dev/null --rate 300/m "http://httpbin:8000/unstable?failure_rate=0.2&call=[1-1200]"
```

Then open Grafana from the first terminal. This command keeps running:

```bash
istioctl dashboard grafana
```

It opens your browser on `http://localhost:3000`. Choose **Dashboards** in the menu, then the folder **istio**, and then **Istio Mesh Dashboard**. Set the time at the top right to **Last 5 minutes**, and wait two minutes:

![The mesh dashboard in Grafana, with httpbin in ambient mode and in sidecar mode](images/mesh-dashboard.png)

The four boxes at the top are for the whole mesh. `Traffic Volume` is close to 10 per second, as it adds up the 5 in sidecar mode and the 5 in ambient mode. The table has a row for `httpbin` in each mode, and answers our three questions:

* **How many calls?** `Requests` is close to the 5 per second that we make in each namespace.
* **How many go wrong?** `Success Rate` is the other way around: it goes up and down around 80%, so about 20% go wrong.
* **How long do they take?** `P50 Latency` is the time that half of the calls stay under. `P90` and `P99` are the same for 90 and 99 out of 100 calls.

> [!WARNING]
> `Success Rate` only counts the status codes in the 500s as errors. A 403 or a 404 is a success here. So when a policy blocks every call to your application, this dashboard still says 100%. Look at the box `4xxs` too.

No call is counted twice, because this dashboard only uses the numbers of one proxy for each of these calls. In sidecar mode that is the sidecar of `curl` (reporter `source`), and in ambient mode the waypoint (reporter `waypoint`).

> [!NOTE]
> The **Istio Service Dashboard** shows more about one application, but it isn't ready for ambient mode. Its **Reporter** list, at the top of the page, only has `source` and `destination`, not `waypoint`. So the requests from `curl` to `httpbin` in ambient mode are missing.

Stop Grafana with Ctrl+C. The calls stop by themselves.

### Clean up

Delete the first namespace, with everything in it:

```bash
kubectl delete namespace metrics-sidecar
```

Then the second one:

```bash
kubectl delete namespace metrics-ambient
```

Then Grafana:

```bash
kubectl delete -f https://raw.githubusercontent.com/istio/istio/1.32.2/samples/addons/grafana.yaml
```

And Prometheus:

```bash
kubectl delete -f https://raw.githubusercontent.com/istio/istio/1.32.2/samples/addons/prometheus.yaml
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how the proxies of Istio measure the calls between your applications, and how Prometheus collects those numbers. With sidecars, both sides count each request. In ambient mode, ztunnel only counts connections, and you need a waypoint to count requests. A dashboard in Grafana shows for both modes how many calls there are, how many go wrong, and how long they take.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
