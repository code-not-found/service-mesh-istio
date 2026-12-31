# Istio Metrics Prometheus Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-metrics/)._

This example shows the metrics that [Istio](https://istio.io/) records for the calls between your applications, and collects them with [Prometheus](https://prometheus.io/). We make the same calls in both [modes of Istio](https://istio.io/latest/docs/overview/dataplane-modes/), sidecar and ambient, and through a gateway, and look at which proxy counts them. Then we use the metrics to answer three questions: how many calls are there, how many go wrong, and how long do they take?

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`). We deploy them twice, in a namespace with sidecars and in one in ambient mode, and install Prometheus to collect the metrics of both. We also add a [`Gateway`](https://gateway-api.sigs.k8s.io/reference/api-types/gateway/), the entry point for calls from outside the cluster, and call `httpbin` through it from your own computer.

## What You Need

* About 17 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md). If you haven't added an application to the mesh before, start with the [sidecar](../istio-sidecar-hello-world/README.md) or the [ambient](../istio-ambient-hello-world/README.md) hello world example.

## How Does Istio Measure Calls?

The calls in the mesh go through the proxies of Istio, and **those proxies count them**. The applications don't have to do anything for it. For HTTP there are [four standard metrics](https://istio.io/latest/docs/reference/config/metrics/): the number of requests, how long they take, and the size of the requests and of the responses. For other traffic, Istio counts connections and bytes.

A proxy only keeps its own numbers, in memory. It offers them as text on port 15020, and **Prometheus comes by to read them**, every 15 seconds in our setup. Prometheus stores what it read, adds up the proxies, and lets you ask questions about it:

```mermaid
flowchart LR
    subgraph sidecar["sidecar mode"]
        s["sidecar<br/>(one per pod)"]
    end
    subgraph ambient["ambient mode"]
        z["ztunnel<br/>(one per node)"]
        w["waypoint<br/>(only where you add one)"]
    end
    g["gateway"]
    p["Prometheus"]
    p -->|reads| s
    p -->|reads| z
    p -->|reads| w
    p -->|reads| g
```

Reading works the same for every proxy. What differs is what each one can count:

| Proxy | What it counts | `reporter` |
| --- | --- | --- |
| **Sidecar** | HTTP requests. Both sides count the same call: the sidecar of the caller, and the one of the application that is called | `source` and `destination` |
| **ztunnel** | Connections and bytes. It doesn't read the HTTP inside them, so it has no paths or status codes | `source` and `destination` |
| **Waypoint** | HTTP requests, once per call | `waypoint` |
| **Gateway** | HTTP requests | `source` |

The `reporter` is a label on every metric, and says which side counted the call. You need it in almost every query: without it, a call between two sidecars counts twice.

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* Gateway API 1.7
* kind 0.33

The example has one file per application, and one per object for the mesh:

```text
istio-metrics
├── curl.yaml
├── httpbin-gateway.yaml
├── httpbin-http-route.yaml
├── httpbin.yaml
├── waypoint.yaml
└── README.md
```

The applications are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository. Prometheus comes from the [samples](https://github.com/istio/istio/tree/1.32.2/samples/addons) too.

We first go through the files, and deploy them in [Run it](#run-it). They don't name a namespace: we choose that when we deploy them.

## Istio Setup

This example runs on the cluster of the [local setup example](../istio-local-setup/README.md), so follow that one first. Then check that Istio is running:

```bash
kubectl get pod -n istio-system
```

The output should look like this, with other letters and numbers at the end of the names:

```text
NAME                      READY   STATUS    RESTARTS   AGE
istio-cni-node-7dffp      1/1     Running   0          53s
istio-cni-node-hsg47      1/1     Running   0          53s
istio-cni-node-xhrfz      1/1     Running   0          53s
istiod-59cf577bbb-vvp7h   1/1     Running   0          52s
ztunnel-cdm59             1/1     Running   0          8s
ztunnel-pp44m             1/1     Running   0          8s
ztunnel-v47jr             1/1     Running   0          8s
```

All pods should be `Running`. The local setup also installed the [Gateway API](https://gateway-api.sigs.k8s.io/), which we need for the gateway and the waypoint. The metrics need no setup: the proxies always count.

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

This diagram shows one call from `curl` to `httpbin` in each mode, and who counts it. The ambient one has a waypoint. The answer goes back the same way.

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

In ambient mode, the call is counted as a request in one place only:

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
Waiting for deployment "prometheus" rollout to finish: 0 of 1 updated replicas are available...
deployment "prometheus" successfully rolled out
```

> [!WARNING]
> This sample is for trying things out. It has no login, and it keeps its data in the pod: when the pod is replaced, the data is gone.

We never tell Prometheus where the proxies are. Istio puts [annotations](https://istio.io/latest/docs/ops/integrations/prometheus/#option-1-metrics-merging) on the pods of its proxies, with the port to read, and Prometheus looks for those. Wait half a minute, so that it had time to read them, and ask which ztunnels it found. `promtool` is the command line tool of Prometheus, and is already in its pod. `up` is a metric that Prometheus makes itself: 1 when it could read the address, and 0 when it couldn't:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (app, instance) (up{app='ztunnel'})"
```

There should be one line for each of our three nodes, with port 15020:

```text
{app="ztunnel", instance="10.244.0.6:15020"} => 1 @[1798655754.222]
{app="ztunnel", instance="10.244.2.3:15020"} => 1 @[1798655754.222]
{app="ztunnel", instance="10.244.1.4:15020"} => 1 @[1798655754.222]
```

> [!TIP]
> Prometheus also has a web page, where you can run the same queries and see them as a graph. `istioctl dashboard prometheus` opens it.

### Sidecar: without the mesh

Create a namespace for the first half of this example:

```bash
kubectl create namespace metrics-sidecar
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

Now make 30 calls. `curl` can do that by itself: it makes a call for every combination of the values between the brackets. So this is `/status/200`, `/status/404` and `/status/500`, ten times each. The `-s` option hides the progress meter, and `-o /dev/null` throws the answers away:

```bash
kubectl exec -n metrics-sidecar deploy/curl -- curl -s -o /dev/null "http://httpbin:8000/status/{200,404,500}?call=[1-10]"
```

It prints nothing. Wait half a minute, so that Prometheus had time to come by, and ask how many requests `httpbin` got:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, response_code) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'})"
```

The answer should be empty. The calls were made, but no proxy saw them.

### Sidecar: with the mesh

Add the namespace to the mesh, with a label:

```bash
kubectl label namespace metrics-sidecar istio-injection=enabled
```

The label only works for new pods, so restart the applications:

```bash
kubectl rollout restart -n metrics-sidecar deployment
```

Wait until the new pods run:

```bash
kubectl rollout status -n metrics-sidecar deployment
```

Then look at the pods:

```bash
kubectl get pod -n metrics-sidecar
```

Both should now show `2/2`: the application and its sidecar. If you still see old pods, wait a few seconds and try again:

```text
NAME                      READY   STATUS    RESTARTS   AGE
curl-6bcc9bfc95-22zt9     2/2     Running   0          17s
httpbin-d6b6876b4-nbkll   2/2     Running   0          17s
```

Make the same 30 calls again:

```bash
kubectl exec -n metrics-sidecar deploy/curl -c curl -- curl -s -o /dev/null "http://httpbin:8000/status/{200,404,500}?call=[1-10]"
```

First we look at the numbers in the proxy itself, before Prometheus is involved. The containers in a pod share their network, so from the `curl` container we can read port 15020 of its sidecar. There are hundreds of lines, and `grep` keeps those of one metric:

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

Wait half a minute, and run the query of before again:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, response_code) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'})"
```

Now there should be six lines:

```text
{reporter="source", response_code="200"} => 10 @[1798655881.019]
{reporter="source", response_code="404"} => 10 @[1798655881.019]
{reporter="source", response_code="500"} => 10 @[1798655881.019]
{reporter="destination", response_code="200"} => 10 @[1798655881.019]
{reporter="destination", response_code="404"} => 10 @[1798655881.019]
{reporter="destination", response_code="500"} => 10 @[1798655881.019]
```

We made 30 calls, and see 60: both sidecars counted each of them. So **pick one side**. We use `destination`, the side of the application that is called, because it also counts calls from applications without a sidecar.

### Calls, errors and response times

A counter only tells the total since the proxy started. To see what is happening now, you need how fast it goes up, and for that we need calls that keep coming. Open a **second terminal**, and start five calls per second for four minutes. `/unstable` answers with a 500 for some of them, here one in five:

```bash
kubectl exec -n metrics-sidecar deploy/curl -c curl -- curl -s -o /dev/null --rate 300/m "http://httpbin:8000/unstable?failure_rate=0.2&call=[1-1200]"
```

Leave it running, and go back to the first terminal. Wait two minutes: we look at the last minute of calls, so there has to be one.

**How many calls?** [`rate`](https://prometheus.io/docs/prometheus/latest/querying/functions/#rate) gives the number per second, here over the last minute:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum(rate(istio_requests_total{reporter='destination', destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'}[1m]))"
```

It should be close to 5:

```text
{} => 4.977777777777777 @[1798656013.232]
```

**How many go wrong?** Divide the calls with a 5xx code by all calls:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum(rate(istio_requests_total{reporter='destination', response_code=~'5..', destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'}[1m])) / sum(rate(istio_requests_total{reporter='destination', destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'}[1m]))"
```

It should be around 0.2, or 20%:

```text
{} => 0.21875000000000003 @[1798656016.412]
```

**How long do they take?** An average hides the slow calls, so we ask for the 95th percentile: 95 out of 100 calls took this long or less. The answer is in milliseconds:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "histogram_quantile(0.95, sum by (le) (rate(istio_request_duration_milliseconds_bucket{reporter='destination', destination_service_name='httpbin', destination_service_namespace='metrics-sidecar'}[1m])))"
```

These calls are fast:

```text
{} => 0.475 @[1798656019.579]
```

This number is an [estimate](https://prometheus.io/docs/practices/histograms/#errors-of-quantile-estimation). The proxy doesn't keep the time of every call. It counts how many were faster than fixed limits, such as 5, 10 or 25 milliseconds, and Prometheus calculates a value between two of them.

> [!NOTE]
> **Don't use these metrics for billing.** When Prometheus misses a reading, the next one makes up for it, because a counter holds the total. But a proxy keeps its counters in memory: when it restarts, the calls since the last reading are lost. And `rate` gives an estimate, not an exact count. The [Prometheus documentation](https://prometheus.io/docs/introduction/overview/#when-does-it-not-fit) says the same: for 100% accuracy, use another system.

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

In the second terminal, make the gateway available on port 8080 of your computer. This command keeps running:

```bash
kubectl port-forward -n metrics-sidecar service/httpbin-gateway-istio 8080:80
```

Then make ten calls from the first terminal. On Windows, type `curl.exe` instead of `curl`, and `NUL` instead of `/dev/null`:

```bash
curl -s -o /dev/null "http://localhost:8080/status/200?call=[1-10]"
```

Wait half a minute, and ask who called `httpbin`:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, source_workload) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-sidecar', source_workload='httpbin-gateway-istio'})"
```

The gateway is a caller like any other, and both sides counted the ten calls:

```text
{reporter="source", source_workload="httpbin-gateway-istio"} => 10 @[1798656071.293]
{reporter="destination", source_workload="httpbin-gateway-istio"} => 10 @[1798656071.293]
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
{destination_workload="httpbin", reporter="source", source_workload="curl"} => 1 @[1798656128.832]
{destination_workload="httpbin", reporter="destination", source_workload="curl"} => 1 @[1798656128.832]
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
{destination_workload="httpbin", reporter="source", source_workload="curl"} => 2 @[1798656170.178]
{destination_workload="httpbin", reporter="destination", source_workload="curl"} => 2 @[1798656170.178]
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

Send the calls to `httpbin` through it, with a label on the `Service`:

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
{reporter="waypoint", response_code="200"} => 10 @[1798656220.974]
{reporter="waypoint", response_code="404"} => 10 @[1798656220.974]
{reporter="waypoint", response_code="500"} => 10 @[1798656220.974]
```

The metric is the same as with sidecars, so the queries for calls, errors and response times work here too. Only the reporter is different: `waypoint`.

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

Then make ten calls from the first terminal, on Windows again with `curl.exe` and `NUL`:

```bash
curl -s -o /dev/null "http://localhost:8080/status/200?call=[1-10]"
```

Wait half a minute, and ask who counted them:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, source_workload) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-ambient', source_workload='httpbin-gateway-istio'})"
```

Only the gateway should have:

```text
{reporter="source", source_workload="httpbin-gateway-istio"} => 10 @[1798656272.705]
```

The waypoint is missing, because calls from a gateway [skip it by default](https://istio.io/latest/docs/ambient/usage/waypoint/#ingress-and-waypoints). So `reporter=~'destination|waypoint'` doesn't have these calls. Another label on the `Service` sends them through the waypoint too:

```bash
kubectl label -n metrics-ambient service httpbin istio.io/ingress-use-waypoint=true
```

Make the ten calls again:

```bash
curl -s -o /dev/null "http://localhost:8080/status/200?call=[1-10]"
```

Wait half a minute, and run the same query:

```bash
kubectl exec -n istio-system deploy/prometheus -c prometheus-server -- promtool query instant http://localhost:9090 "sum by (reporter, source_workload) (istio_requests_total{destination_service_name='httpbin', destination_service_namespace='metrics-ambient', source_workload='httpbin-gateway-istio'})"
```

The waypoint should now have counted the last ten:

```text
{reporter="source", source_workload="httpbin-gateway-istio"} => 20 @[1798656317.135]
{reporter="waypoint", source_workload="httpbin-gateway-istio"} => 10 @[1798656317.135]
```

Stop the `port-forward` with Ctrl+C.

### Clean up

Delete the first namespace, with everything in it:

```bash
kubectl delete namespace metrics-sidecar
```

Then the second one:

```bash
kubectl delete namespace metrics-ambient
```

And Prometheus:

```bash
kubectl delete -f https://raw.githubusercontent.com/istio/istio/1.32.2/samples/addons/prometheus.yaml
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how the proxies of Istio count the calls between your applications, and how Prometheus collects those numbers. With sidecars, both sides count each request. In ambient mode, ztunnel only counts connections, and you need a waypoint to count requests. With the same few queries, you can see in both modes how many calls there are, how many go wrong, and how long they take.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
