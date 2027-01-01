# Istio Tracing Jaeger Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-tracing/)._

This example follows one call through several applications with [Istio](https://istio.io/), and shows it in [Jaeger](https://www.jaegertracing.io/), an open source tool that collects the steps of a call, stores them, and shows on a web page how long each one took. We first see the trace break in two, because an application doesn't pass on the headers that hold it together, and then repair it. We do this in both [modes of Istio](https://istio.io/latest/docs/overview/dataplane-modes/), sidecar and ambient, and look at how many calls to trace.

## What You Will Build

Three applications in a row, on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) calls `forwarder`, and that one calls a provider (`httpbin`). Both `forwarder` and `httpbin` take a second to do their work. We install Jaeger, tell Istio to send its traces there, and find out where the time goes. `forwarder` is a small application of our own, with a switch that makes it pass on the trace headers or not.

## What You Need

* About 21 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md). If you haven't added an application to the mesh before, start with the [sidecar](../istio-sidecar-hello-world/README.md) or the [ambient](../istio-ambient-hello-world/README.md) hello world example.

## How Does Istio Trace Calls?

A **trace** is the story of one call: every step it took, and how long each step lasted. One step is a **span**. The calls in the mesh go through the proxies of Istio, and [those proxies make the spans](https://istio.io/latest/docs/tasks/observability/distributed-tracing/overview/). There are three kinds of proxies in this example:

* **Sidecar**: runs next to an application, in the same pod. This is the proxy of sidecar mode.
* **[ztunnel](https://istio.io/latest/docs/ambient/overview/#ztunnel)**: runs once on every node, and is shared by the pods there. This is the proxy of ambient mode.
* **[Waypoint](https://istio.io/latest/docs/ambient/overview/#waypoint-proxies)**: runs in a pod of its own, in ambient mode. You only add one where you need it.

The sidecar and the waypoint are **the same program**: [Envoy](https://www.envoyproxy.io/), an open source proxy that Istio uses in different places. **ztunnel is not an Envoy**, but a program of its own, made for ambient mode. That matters for tracing. Envoy reads HTTP, so it can make a span for every call. ztunnel doesn't, and makes no spans. So **in ambient mode, you need a waypoint** to see a trace.

The proxies send their spans to a tool that stores and shows them, in our case Jaeger. The idea is the same in both modes. Only the proxies between two applications differ:

```mermaid
flowchart LR
    a["application A"] -->|calls| p1["proxy"] --> b["application B"] -->|calls| p2["proxy"] --> c["application C"]
    p1 -.->|spans| j["Jaeger"]
    p2 -.->|spans| j
```

Jaeger gets the spans one by one, from different proxies. To know which ones belong together, it needs an ID that is the same in all of them. The first proxy makes that ID, and sends it along with the call in a header, [`traceparent`](https://www.w3.org/TR/trace-context/#traceparent-header).

This is where Istio needs your help. The proxies see a call go in to application B, and another call come out, but they can't know that the second one was made because of the first. Only the application knows that. So **every application has to copy the trace headers from the call it receives to the calls it makes**. The [Istio documentation](https://istio.io/latest/docs/tasks/observability/distributed-tracing/overview/) asks for these three:

| Header | What it does |
| --- | --- |
| `traceparent` | Holds the ID of the trace, and the ID of the last span |
| `tracestate` | Holds extra information from tracing tools. It isn't always there |
| `x-request-id` | The ID that the proxy gave the request. It also holds the decision to trace this call or not |

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* Gateway API 1.7
* kind 0.33

The example has one file per application, and one per object for the mesh:

```text
istio-tracing
├── images
├── curl.yaml
├── forwarder.yaml
├── httpbin.yaml
├── istio-tracing.yaml
├── telemetry.yaml
├── waypoint.yaml
└── README.md
```

`curl` and `httpbin` are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository. Jaeger comes from the [samples](https://github.com/istio/istio/tree/1.32.2/samples/addons) too.

We first go through the files, and deploy them in [Run it](#run-it). Most of them don't name a namespace: we choose that when we deploy them.

## Istio Setup

This example runs on the cluster of the [local setup example](../istio-local-setup/README.md), so follow that one first. Then check that Istio is running:

```bash
kubectl get pod -n istio-system
```

The output should look like this, with other letters and numbers at the end of the names:

```text
NAME                      READY   STATUS    RESTARTS   AGE
istio-cni-node-mgqn2      1/1     Running   0          48s
istio-cni-node-rmkkk      1/1     Running   0          48s
istio-cni-node-vx7hx      1/1     Running   0          48s
istiod-59cf577bbb-wwtbp   1/1     Running   0          48s
ztunnel-dqszz             1/1     Running   0          10s
ztunnel-fv56k             1/1     Running   0          10s
ztunnel-jrbdh             1/1     Running   0          10s
```

All pods should be `Running`. The local setup also installed the [Gateway API](https://gateway-api.sigs.k8s.io/), which we need for the waypoint.

## Define the Provider

The provider is [go-httpbin](https://github.com/mccutchen/go-httpbin), a small web server made for testing HTTP clients. We use it because the caller can choose the answer: `/delay/1` takes one second.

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

This is plain Kubernetes: nothing in the file mentions Istio. The `Service` receives calls on port 8000, and passes them on to port 8080 of the pod. The name of the port, `http`, tells Istio [which protocol](https://istio.io/latest/docs/ops/configuration/traffic-management/protocol-selection/) to expect. That matters here, because a proxy only makes spans for calls that it can read.

## Define the Application in the Middle

`forwarder` is the application that receives a call and makes another one. It is a small web server in Python, without any library. The code is in a [`ConfigMap`](https://kubernetes.io/docs/concepts/configuration/configmap/), so we don't have to build an image:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: forwarder
data:
  app.py: |
    import os
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.request import Request, urlopen

    TRACE_HEADERS = ["traceparent", "tracestate", "x-request-id"]
    PASS_ON = os.environ["PASS_ON_TRACE_HEADERS"] == "true"


    class Forwarder(BaseHTTPRequestHandler):
        def do_GET(self):
            # Our own work, which takes a second
            time.sleep(1)

            # A new request starts without the headers of the one we received
            request = Request("http://httpbin:8000/delay/1")
            if PASS_ON:
                for name in TRACE_HEADERS:
                    if name in self.headers:
                        request.add_header(name, self.headers[name])
            with urlopen(request) as response:
                response.read()

            self.send_response(200)
            self.end_headers()
            self.wfile.write(f"traceparent: {self.headers.get('traceparent', 'none')}\n".encode())


    ThreadingHTTPServer(("", 8080), Forwarder).serve_forever()
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: forwarder
---
apiVersion: v1
kind: Service
metadata:
  name: forwarder
  labels:
    app: forwarder
spec:
  ports:
  - name: http
    port: 8000
    targetPort: 8080
  selector:
    app: forwarder
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: forwarder
spec:
  replicas: 1
  selector:
    matchLabels:
      app: forwarder
      version: v1
  template:
    metadata:
      labels:
        app: forwarder
        version: v1
    spec:
      terminationGracePeriodSeconds: 0
      serviceAccountName: forwarder
      containers:
      - name: forwarder
        image: docker.io/library/python:3.14-alpine
        command: ["python", "/app/app.py"]
        env:
        - name: PASS_ON_TRACE_HEADERS
          value: "false"
        ports:
        - containerPort: 8080
        volumeMounts:
        - name: app
          mountPath: /app
      volumes:
      - name: app
        configMap:
          name: forwarder
```

* **`time.sleep(1)`** stands for the work of the application itself. It makes the steps of the call easy to tell apart in Jaeger.
* **`request = Request(…)`** makes a new request to `httpbin`. It starts empty: nothing from the call that came in goes into it by itself.
* **`TRACE_HEADERS`** has the three headers of the table above. The loop copies them to the new request, but only when `PASS_ON_TRACE_HEADERS` is `true`. We start with `false`, to see what happens without.
* **The answer** is the `traceparent` that the application received, so that we can follow the call in Jaeger.

In a real application, you often don't write this loop yourself. Tracing libraries such as [OpenTelemetry](https://opentelemetry.io/docs/concepts/context-propagation/) can copy the headers for you. Check that `x-request-id` is one of them: we show why in [Why x-request-id matters](#sidecar-why-x-request-id-matters).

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

## Define Where the Traces Go

The traces go to Jaeger, which we [install later on](#install-jaeger), next to Istio in the namespace `istio-system`. Istio has to know where to find it. That is part of the configuration of Istio itself, so this file isn't for `kubectl` but for `istioctl install`:

```yaml
apiVersion: install.istio.io/v1alpha1
kind: IstioOperator
spec:
  profile: ambient
  meshConfig:
    accessLogFile: /dev/stdout
    extensionProviders:
    - name: jaeger
      opentelemetry:
        service: jaeger-collector.istio-system.svc.cluster.local
        port: 4317
```

* **`profile`** and **`accessLogFile`** are the options of the local setup. We repeat them, because an option that isn't in the file goes back to its default. Don't let the name `ambient` confuse you: this profile installs what both modes need, sidecar mode too.
* **`extensionProviders`** is a list of tools that Istio can send data to. Ours gets the name `jaeger`.
* **`opentelemetry`** is the format of the spans, not the tool. Jaeger understands the [OpenTelemetry protocol](https://opentelemetry.io/docs/specs/otlp/), and so do most other tracing tools.
* **`service`** and **`port`** are the address of Jaeger in the cluster. `jaeger-collector` is the `Service` that receives the spans, and it comes with the installation of Jaeger.

This only makes Jaeger known. No proxy sends anything yet.

## Define What to Trace

A [`Telemetry`](https://istio.io/latest/docs/reference/config/telemetry/) object turns tracing on, for the namespace that you create it in:

```yaml
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata:
  name: tracing
spec:
  tracing:
  - providers:
    - name: jaeger
    randomSamplingPercentage: 100
```

* **`providers`** refers to the name in the previous file.
* **`randomSamplingPercentage: 100`** traces every call. We lower it in [How many calls to trace](#sidecar-how-many-calls-to-trace). Without this line, Istio traces [1% of them](https://istio.io/latest/docs/tasks/observability/distributed-tracing/telemetry-api/#customizing-trace-sampling), and you would make a call and find nothing in Jaeger.

> [!NOTE]
> Istio uses only one `Telemetry` for a whole namespace: the oldest. A second one has no effect, and `kubectl` doesn't warn you. So if your namespace already has one, for the access log for example, add the `tracing` part to that one.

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

It is a `Gateway` of the class `istio-waypoint`, for calls inside the mesh. **`HBONE`**, on port 15008, is the [encrypted tunnel](https://istio.io/latest/docs/ambient/architecture/hbone/) between ztunnel and the waypoint.

## How it works

### Sidecar mode

This diagram shows one call in sidecar mode, when `forwarder` passes on the headers. The trace ID, here `c9db…`, stays the same all the way. The answers go back the same way.

```mermaid
sequenceDiagram
    participant C as curl
    participant P1 as sidecar of curl
    participant P2 as sidecar of<br/>forwarder
    participant F as forwarder
    participant P3 as sidecar of httpbin
    participant H as httpbin
    C->>P1: GET /
    Note over P1: starts trace c9db…<br/>span 1
    P1->>P2: traceparent: c9db…
    Note over P2: span 2
    P2->>F: traceparent: c9db…
    Note over F: waits a second, and copies<br/>the headers to a new request
    F->>P2: GET /delay/1<br/>traceparent: c9db…
    Note over P2: span 3
    P2->>P3: traceparent: c9db…
    Note over P3: span 4
    P3->>H: GET /delay/1
```

Every sidecar sends its spans to Jaeger in the background. When `forwarder` doesn't copy the headers, its sidecar gets a request without a trace ID, and starts a new trace.

### Ambient mode

The applications and the calls are the same in ambient mode, but the waypoint is the only one that makes spans, one for each call that it passes on. Both calls go through **the same waypoint**, as there is one for the whole namespace. The diagram shows it twice, to keep the order of the steps clear:

```mermaid
sequenceDiagram
    participant C as curl
    participant W1 as waypoint
    participant F as forwarder
    participant W2 as waypoint<br/>(the same one)
    participant H as httpbin
    C->>W1: GET /
    Note over W1: starts trace a2d7…<br/>span 1
    W1->>F: traceparent: a2d7…
    Note over F: waits a second, and copies<br/>the headers to a new request
    F->>W2: GET /delay/1<br/>traceparent: a2d7…
    Note over W2: span 2
    W2->>H: GET /delay/1
```

The calls also go through ztunnel, on their way to the waypoint and from there to the application. We left it out, because it doesn't read HTTP and makes no spans.

## Run it

Run the commands in the folder of this example. If you are still in the folder of another example, go there with:

```bash
cd ../istio-tracing
```

### Install Jaeger

Istio has a [sample](https://istio.io/latest/docs/ops/integrations/jaeger/) that installs Jaeger in the namespace `istio-system`:

```bash
kubectl apply -f https://raw.githubusercontent.com/istio/istio/1.32.2/samples/addons/jaeger.yaml
```

Wait until it runs. The `-n` option is short for `--namespace`, and says which namespace a command is for:

```bash
kubectl rollout status -n istio-system deployment/jaeger
```

The last line should say that it is rolled out:

```text
deployment "jaeger" successfully rolled out
```

> [!WARNING]
> This sample is for trying things out. It has no login, and it keeps its data in the pod: when the pod is replaced, the traces are gone.

Now tell Istio about it. This is the same command as in the local setup, but with our file:

```bash
istioctl install -f istio-tracing.yaml -y
```

> [!WARNING]
> This command sets the whole configuration of Istio: everything that isn't in our file goes back to its default. Did you change that configuration before, for example in another tutorial? Then add those changes to `istio-tracing.yaml` first, or they are gone. The `istioctl install` in [Clean up](#clean-up) also removes them, because it goes back to the local setup.

It only changes the configuration of Istio, so its pods don't restart. Look at the result:

```bash
kubectl get configmap -n istio-system istio -o jsonpath="{.data.mesh}"
```

Among the other options, there should now be a provider with the name `jaeger`. This is that part of the output:

```text
extensionProviders:
- name: jaeger
  opentelemetry:
    port: 4317
    service: jaeger-collector.istio-system.svc.cluster.local
```

### Sidecar: deploy the applications

Create a namespace for the first part of this example:

```bash
kubectl create namespace tracing-sidecar
```

Add it to the mesh in sidecar mode, with a label. Every pod that starts in this namespace from now on gets a sidecar:

```bash
kubectl label namespace tracing-sidecar istio-injection=enabled
```

Deploy the three applications in it:

```bash
kubectl apply -n tracing-sidecar -f httpbin.yaml -f forwarder.yaml -f curl.yaml
```

Wait until all of them run:

```bash
kubectl wait -n tracing-sidecar --for=condition=Available deployment --all
```

It should print a line for each of them:

```text
deployment.apps/curl condition met
deployment.apps/forwarder condition met
deployment.apps/httpbin condition met
```

Then look at the pods:

```bash
kubectl get pod -n tracing-sidecar
```

All three should show `2/2`: the application and its sidecar:

```text
NAME                         READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-qhhrd         2/2     Running   0          13s
forwarder-5956df58ff-76vr9   2/2     Running   0          13s
httpbin-66858df76d-9wmtz     2/2     Running   0          13s
```

Call `forwarder`. The pod of `curl` has two containers, and `-c curl` picks ours. The `-s` option hides the progress meter:

```bash
kubectl exec -n tracing-sidecar deploy/curl -c curl -- curl -s http://forwarder:8000/
```

After two seconds, one for `forwarder` and one for `httpbin`, it answers that it got no `traceparent`:

```text
traceparent: none
```

The sidecars are there, and Istio knows about Jaeger, but **tracing is off by default**.

### Sidecar: a broken trace

Turn it on for this namespace:

```bash
kubectl apply -n tracing-sidecar -f telemetry.yaml
```

**Wait a minute.** The sidecars keep the connection of our previous call open to use it again, and calls over that connection still follow the old configuration, without tracing. When we waited only half a minute, some spans were missing.

Then make the call again:

```bash
kubectl exec -n tracing-sidecar deploy/curl -c curl -- curl -s http://forwarder:8000/
```

Now there is a `traceparent`. The sidecar of `curl` started the trace, and the one of `forwarder` added its own span:

```text
traceparent: 00-61f9d964b5b852575bee51a3bd9390ff-92246796e435328c-01
```

It has [four parts](https://www.w3.org/TR/trace-context/#traceparent-header-field-values), with a `-` between them: the version (`00`), the ID of the trace, the ID of the last span, and `01`. That last one says that this call is traced. It is `00` when it isn't.

Open Jaeger to see the trace. This command makes it available on your computer. It keeps running, so use a **second terminal**:

```bash
istioctl dashboard jaeger --browser=false
```

It prints `http://localhost:16686`, but **don't use that address**: Jaeger isn't there, and you get a 404. Open this one in your browser:

```text
http://localhost:16686/jaeger/search
```

> [!NOTE]
> The sample of Istio sets up Jaeger under the path `/jaeger`, with the option `base_path` in its [configuration](https://github.com/istio/istio/blob/1.32.2/samples/addons/jaeger.yaml). `istioctl` doesn't add that path. Without `--browser=false`, it would open the page that can't be found.

Choose `forwarder.tracing-sidecar` under **Service**, and click **Find Traces**. If it isn't in the list yet, wait a few seconds and reload the page: the sidecars don't send every span right away.

![The search page of Jaeger, with two traces of two spans each](images/broken-trace.png)

We made one call, and there are **two traces**, each with two spans. One is `curl` calling `forwarder`, which took two seconds. The other is `forwarder` calling `httpbin`, which took one. Nothing says that they have something to do with each other, so you can't see that half of those two seconds went to `httpbin`.

### Sidecar: a complete trace

Make `forwarder` pass on the headers. This changes the variable in its `Deployment`, so a new pod starts:

```bash
kubectl set env -n tracing-sidecar deployment/forwarder PASS_ON_TRACE_HEADERS=true
```

Wait until it runs:

```bash
kubectl rollout status -n tracing-sidecar deployment/forwarder
```

Make the same call:

```bash
kubectl exec -n tracing-sidecar deploy/curl -c curl -- curl -s http://forwarder:8000/
```

The answer is a new `traceparent`:

```text
traceparent: 00-c9db00f21d355878e968c68bc679874a-cec096f99a3fb338-01
```

To find this trace in Jaeger, you need **only the trace ID**: the 32 characters between the first and the second `-`. In our case, that is:

```text
c9db00f21d355878e968c68bc679874a
```

Copy the ID from your own output, paste it in **Lookup by Trace ID** at the top of the page of Jaeger, and press Enter. With the whole `traceparent`, you get an error that the ID is too long. This is the trace:

![One trace in Jaeger, with four spans from curl to httpbin](images/complete-trace.png)

Now there is **one trace with four spans**. Read it from top to bottom:

1. `curl`: its sidecar sends the call.
2. `forwarder`: its sidecar receives it.
3. `forwarder`: the same sidecar sends the call to `httpbin`.
4. `httpbin`: its sidecar receives it.

Each bar shows when a span started and how long it took. The first two took about two seconds, the whole call. The last two start a second later: until then, `forwarder` was doing its own work. The rest of the time went to `httpbin`.

### Sidecar: how many calls to trace

Until now, **every** call was traced, because we set `randomSamplingPercentage` to 100 in `telemetry.yaml`. That is handy when you try things out. In production, it is often too much: one call makes four spans here, so with 100 calls per second, Jaeger has to store 400 spans per second. That is why you usually trace only a part of the calls. This is called **sampling**.

To see what that does, trace half of the calls. This command changes the percentage from 100 to 50, in the `Telemetry` in the cluster. The file stays as it is, because we need it again for ambient mode:

```bash
kubectl patch telemetry tracing -n tracing-sidecar --type json -p "[{op: replace, path: /spec/tracing/0/randomSamplingPercentage, value: 50}]"
```

Wait ten seconds, and make ten calls. `curl` makes one for every number between the brackets, and `-Z` makes them at the same time:

```bash
kubectl exec -n tracing-sidecar deploy/curl -c curl -- curl -s -Z "http://forwarder:8000/?call=[1-10]"
```

Look at the end of each line: `01` means that the call is traced, and `00` that it isn't. Every call has a chance of one in two, so you don't always get exactly five of each. We got three that are traced:

```text
traceparent: 00-8862a377fa41d13e56ed82f3c29c7f35-e5106627f3f048d7-00
traceparent: 00-52ca86fbb391dfd08cf2b0be258be22c-256cb6d718eb2581-01
traceparent: 00-9a7af51b6a4ed0b022e9b2bf7aad2f8a-0e00d38df7038241-00
traceparent: 00-833b87d1e995e28fe5674efb1ca7662b-faf0cb6a8d1fee79-00
traceparent: 00-e9c4b2e8cbe5e03d6f048253194ba65c-5cd83feaa725a735-00
traceparent: 00-85ffb95a24e99e841e299155a647e0e6-4cf111a0e709d08e-01
traceparent: 00-aae022c95586e3b37d6335b0b903faf3-d1803ca986d33d54-00
traceparent: 00-831ca87238c326a52abc580d472d5c58-d150ec28ea8ab91c-01
traceparent: 00-036d387e13f9a39ad9647fdf2f93522a-8206bc861f0ca9ff-00
traceparent: 00-c16590dd02d29b36322b64ef84a16403-7847a74786330c7c-00
```

Look up the trace ID of a line that ends in `01`. Jaeger shows the whole trace, with its four spans. Then try one that ends in `00`: Jaeger answers `trace not found`. That call worked just as well, but the proxies didn't send any spans for it.

> [!TIP]
> When you leave `randomSamplingPercentage` out, Istio traces only [1% of the calls](https://istio.io/latest/docs/tasks/observability/distributed-tracing/telemetry-api/#customizing-trace-sampling). That default is built into Istio, so you don't see it in the `Telemetry` or in the configuration. If you turn on tracing for your own applications and find nothing in Jaeger, check this first.

### Sidecar: why x-request-id matters

There is nothing to run in this part. It explains why `forwarder` has to pass on `x-request-id` too, and not only `traceparent`.

**How does a proxy decide if a call is traced?** At 50%, it is like tossing a coin. The first proxy, the sidecar of `curl`, does that for every call, and writes the result in two headers. These are the headers of two of our calls, with a part of the IDs left out:

| Result | `traceparent` | `x-request-id` |
| --- | --- | --- |
| Traced | `00-d0f6…-9f83…-01` | `438e06ed-68f2-9884-…` |
| Not traced | `00-e4b0…-d663…-00` | `53cc0580-c914-4450-…` |

You already know the `01` and `00` at the end of `traceparent`. In [`x-request-id`](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_conn_man/headers#x-request-id), the result is the first character of the third group: a `9` means traced, and a `4` not traced. The [documentation of Envoy](https://www.envoyproxy.io/docs/envoy/latest/api-v3/extensions/request_id/uuid/v3/uuid.proto#extensions-request-id-uuid-v3-uuidrequestidconfig) describes both.

**Why are there two headers?** Each has its own job:

* **`traceparent`** holds the trace ID, so that Jaeger knows which spans belong together.
* **`x-request-id`** tells the next proxy what the first one decided. This is where the proxies of Istio look, because [Envoy uses this header for sampling](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/observability/tracing#trace-context-propagation) by default. The `01` in `traceparent` isn't enough for them.

**What if `forwarder` doesn't pass on `x-request-id`?** Take a call that is traced. When `forwarder` calls `httpbin`, its sidecar looks for the header:

```mermaid
flowchart TD
    a["sidecar of curl tosses the coin:<br/>traced"] --> b["forwarder calls httpbin"]
    b -->|"with x-request-id"| c["sidecar of forwarder<br/>sees the 9: traced"]
    b -->|"without x-request-id"| d["sidecar of forwarder<br/>tosses the coin again"]
    c --> e["complete trace"]
    d -->|"traced"| e
    d -->|"not traced"| f["the call to httpbin<br/>is missing"]
```

Without the header, the sidecar takes it for a new call that nobody has decided about yet. So it makes a new `x-request-id`, and tosses the coin again. Half of the time, the result is different from the first one, and the trace stops at `forwarder`.

We tried both, with 100 calls at 50%. With `x-request-id`, 47 calls were traced, and all 47 traces were complete. Without it, 50 calls were traced, and in 27 of those traces, the call to `httpbin` was missing.

At 100%, you don't notice any of this, as the result is always "traced". It only goes wrong when you lower the percentage, which is often in production. So **always pass on all three headers**, also when your traces look complete in a test environment.

### Ambient: with ztunnel

For the second part, create another namespace, and add it to the mesh in ambient mode:

```bash
kubectl create namespace tracing-ambient
```

The label is a different one than for sidecars:

```bash
kubectl label namespace tracing-ambient istio.io/dataplane-mode=ambient
```

Deploy the same applications, and turn on tracing right away:

```bash
kubectl apply -n tracing-ambient -f telemetry.yaml -f httpbin.yaml -f forwarder.yaml -f curl.yaml
```

Make `forwarder` pass on the headers here too:

```bash
kubectl set env -n tracing-ambient deployment/forwarder PASS_ON_TRACE_HEADERS=true
```

Wait until its new pod runs:

```bash
kubectl rollout status -n tracing-ambient deployment/forwarder
```

And check the others:

```bash
kubectl wait -n tracing-ambient --for=condition=Available deployment --all
```

It should print a line for each of the three:

```text
deployment.apps/curl condition met
deployment.apps/forwarder condition met
deployment.apps/httpbin condition met
```

Make the call:

```bash
kubectl exec -n tracing-ambient deploy/curl -- curl -s http://forwarder:8000/
```

There is no `traceparent`, although tracing is on and the namespace is in the mesh:

```text
traceparent: none
```

ztunnel, the proxy on each node, encrypts the calls but doesn't read the HTTP inside them. So it can't add a header, and it makes no spans.

### Ambient: with a waypoint

We need a proxy that reads HTTP. Create the waypoint:

```bash
kubectl apply -n tracing-ambient -f waypoint.yaml
```

Wait until it runs:

```bash
kubectl rollout status -n tracing-ambient deployment/waypoint
```

The last line should say that it is rolled out:

```text
deployment "waypoint" successfully rolled out
```

Send the calls to all services in the namespace through the waypoint, with a label:

```bash
kubectl label namespace tracing-ambient istio.io/use-waypoint=waypoint
```

Wait ten seconds, and make the call again:

```bash
kubectl exec -n tracing-ambient deploy/curl -- curl -s http://forwarder:8000/
```

Now it is traced:

```text
traceparent: 00-a2d79b9471ab73dd30f3312161c3b633-916c0a5226c414d8-01
```

Look it up in Jaeger, again with only the trace ID, here `a2d79b9471ab73dd30f3312161c3b633`. After a few seconds, it is there:

![One trace in Jaeger, with two spans from the waypoint](images/ambient-trace.png)

It is one trace again, but with **two spans instead of four**. The waypoint makes one span per call, where the two sidecars each made one. You still see that `httpbin` took half of the time. Two things are different:

* **The names** are those of the services that are called, with their full address: `httpbin.tracing-ambient.svc.cluster.local`. Search for that name in Jaeger, not for `httpbin.tracing-ambient`.
* **`curl` isn't in the list.** The spans are named after who is called, and nobody calls `curl`.

You can still find out who made the call. Click on the first span, then on **Tags**, and scroll down to `istio.source_workload`:

![The tags of the first span in Jaeger, with forwarder as the destination and curl as the source](images/ambient-tags.png)

The waypoint writes down both sides of every call: `istio.source_workload` is the application that made it, here `curl`, and `istio.destination_workload` the one that received it, here `forwarder`.

Passing on the headers is just as necessary here. Without them, the waypoint starts a new trace for the call to `httpbin`, and you get two traces of one span each.

### Clean up

Stop `istioctl dashboard` with Ctrl+C in the second terminal. Then delete the first namespace, with everything in it:

```bash
kubectl delete namespace tracing-sidecar
```

Then the second one:

```bash
kubectl delete namespace tracing-ambient
```

And Jaeger:

```bash
kubectl delete -f https://raw.githubusercontent.com/istio/istio/1.32.2/samples/addons/jaeger.yaml
```

Istio still has the provider in its configuration. Both modes share that configuration, so one command takes it out for both. It is the same one as in the local setup:

```bash
istioctl install --set profile=ambient --set meshConfig.accessLogFile=/dev/stdout -y
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how to send the traces of Istio to Jaeger, and why a trace breaks when an application doesn't pass on `traceparent`, `tracestate` and `x-request-id`. With sidecars, you get two spans for each call. In ambient mode, you need a waypoint, and get one. Istio traces 1% of the calls by default, and the percentage in the `Telemetry` decides how much you store.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
