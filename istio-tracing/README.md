# Istio Tracing Jaeger Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-tracing/)._

This example follows one call through several applications with [Istio](https://istio.io/), and shows it in [Jaeger](https://www.jaegertracing.io/). We first see the trace break in two, because an application doesn't pass on the headers that hold it together, and then repair it. We do this in both [modes of Istio](https://istio.io/latest/docs/overview/dataplane-modes/), sidecar and ambient, and look at how many calls to trace.

## What You Will Build

Three applications in a row, on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) calls `recommendations`, and that one calls a provider (`httpbin`), which is slow. We install Jaeger, tell Istio to send its traces there, and find out where the time goes. `recommendations` is a small application of our own, with a switch that makes it pass on the trace headers or not.

## What You Need

* About 18 minutes to read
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

The proxies send their spans to a tool that stores and shows them, in our case Jaeger. In sidecar mode, that looks like this:

```mermaid
flowchart LR
    c["curl<br/>+ sidecar (Envoy)"] -->|calls| r["recommendations<br/>+ sidecar (Envoy)"] -->|calls| h["httpbin<br/>+ sidecar (Envoy)"]
    c -.->|spans| j["Jaeger"]
    r -.->|spans| j
    h -.->|spans| j
```

Jaeger gets the spans one by one, from different proxies. To know which ones belong together, it needs an ID that is the same in all of them. The first proxy makes that ID, and sends it along with the call in a header, [`traceparent`](https://www.w3.org/TR/trace-context/#traceparent-header).

This is where Istio needs your help. A proxy sees a call come in to `recommendations`, and another call go out, but it can't know that the second one was made because of the first. Only the application knows that. So **every application has to copy the trace headers from the call it receives to the calls it makes**. The [Istio documentation](https://istio.io/latest/docs/tasks/observability/distributed-tracing/overview/) asks for these three:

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
├── httpbin.yaml
├── istio-tracing.yaml
├── recommendations.yaml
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

`recommendations` is the application that receives a call and makes another one. It is a small web server in Python, without any library. The code is in a [`ConfigMap`](https://kubernetes.io/docs/concepts/configuration/configmap/), so we don't have to build an image:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: recommendations
data:
  app.py: |
    import os
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.request import Request, urlopen

    TRACE_HEADERS = ["traceparent", "tracestate", "x-request-id"]
    PASS_ON = os.environ["PASS_ON_TRACE_HEADERS"] == "true"


    class Recommendations(BaseHTTPRequestHandler):
        def do_GET(self):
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


    ThreadingHTTPServer(("", 8080), Recommendations).serve_forever()
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: recommendations
---
apiVersion: v1
kind: Service
metadata:
  name: recommendations
  labels:
    app: recommendations
spec:
  ports:
  - name: http
    port: 8000
    targetPort: 8080
  selector:
    app: recommendations
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: recommendations
spec:
  replicas: 1
  selector:
    matchLabels:
      app: recommendations
      version: v1
  template:
    metadata:
      labels:
        app: recommendations
        version: v1
    spec:
      terminationGracePeriodSeconds: 0
      serviceAccountName: recommendations
      containers:
      - name: recommendations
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
          name: recommendations
```

* **`request = Request(…)`** makes a new request to `httpbin`. It starts empty: nothing from the call that came in goes into it by itself.
* **`TRACE_HEADERS`** has the three headers of the table above. The loop copies them to the new request, but only when `PASS_ON_TRACE_HEADERS` is `true`. We start with `false`, to see what happens without.
* **The answer** is the `traceparent` that the application received, so that we can follow the call in Jaeger.

In a real application, you often don't write this loop yourself. Tracing libraries such as [OpenTelemetry](https://opentelemetry.io/docs/concepts/context-propagation/) can copy the headers for you. Check that `x-request-id` is one of them: we show why in [How many calls to trace](#sidecar-how-many-calls-to-trace).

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

Istio has to know where Jaeger is. That is part of the configuration of Istio itself, so this file isn't for `kubectl` but for `istioctl install`:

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

* **`profile`** and **`accessLogFile`** are the options of the local setup. We repeat them, because an option that isn't in the file goes back to its default.
* **`extensionProviders`** is a list of tools that Istio can send data to. Ours gets the name `jaeger`.
* **`opentelemetry`** is the format of the spans, not the tool. Jaeger understands the [OpenTelemetry protocol](https://opentelemetry.io/docs/specs/otlp/) on port 4317, and so do most other tracing tools.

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
* **`randomSamplingPercentage: 100`** traces every call. Without this line, Istio traces [1% of them](https://istio.io/latest/docs/tasks/observability/distributed-tracing/telemetry-api/#customizing-trace-sampling), and you would make a call and find nothing in Jaeger.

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

This diagram shows one call in sidecar mode, when `recommendations` passes on the headers. The trace ID, here `1764…`, stays the same all the way. The answers go back the same way.

```mermaid
sequenceDiagram
    participant C as curl
    participant P1 as sidecar of curl
    participant P2 as sidecar of<br/>recommendations
    participant R as recommendations
    participant P3 as sidecar of httpbin
    participant H as httpbin
    C->>P1: GET /
    Note over P1: starts trace 1764…<br/>span 1
    P1->>P2: traceparent: 1764…
    Note over P2: span 2
    P2->>R: traceparent: 1764…
    Note over R: copies the headers<br/>to a new request
    R->>P2: GET /delay/1<br/>traceparent: 1764…
    Note over P2: span 3
    P2->>P3: traceparent: 1764…
    Note over P3: span 4
    P3->>H: GET /delay/1
```

Every sidecar sends its spans to Jaeger in the background. When `recommendations` doesn't copy the headers, its sidecar gets a request without a trace ID, and starts a new trace.

### Ambient mode

In ambient mode, the waypoint is the only one that makes spans, one for each call that it passes on:

```mermaid
sequenceDiagram
    participant C as curl
    participant W as waypoint
    participant R as recommendations
    participant H as httpbin
    C->>W: GET /
    Note over W: starts a trace<br/>span 1
    W->>R: traceparent
    Note over R: copies the headers<br/>to a new request
    R->>W: GET /delay/1<br/>traceparent
    Note over W: span 2
    W->>H: GET /delay/1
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
Waiting for deployment "jaeger" rollout to finish: 0 of 1 updated replicas are available...
deployment "jaeger" successfully rolled out
```

> [!WARNING]
> This sample is for trying things out. It has no login, and it keeps its data in the pod: when the pod is replaced, the traces are gone.

Now tell Istio about it. This is the same command as in the local setup, but with our file:

```bash
istioctl install -f istio-tracing.yaml -y
```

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

### Sidecar: without the mesh

Create a namespace for the first part of this example:

```bash
kubectl create namespace tracing-sidecar
```

Deploy the three applications in it:

```bash
kubectl apply -n tracing-sidecar -f httpbin.yaml -f recommendations.yaml -f curl.yaml
```

Wait until all of them run:

```bash
kubectl wait -n tracing-sidecar --for=condition=Available deployment --all
```

It should print a line for each of them:

```text
deployment.apps/curl condition met
deployment.apps/httpbin condition met
deployment.apps/recommendations condition met
```

Call `recommendations`. The `-s` option hides the progress meter:

```bash
kubectl exec -n tracing-sidecar deploy/curl -- curl -s http://recommendations:8000/
```

After a second, it answers that it got no `traceparent`. Nobody added one:

```text
traceparent: none
```

### Sidecar: with the mesh

Add the namespace to the mesh, with a label:

```bash
kubectl label namespace tracing-sidecar istio-injection=enabled
```

The label only works for new pods, so restart the applications:

```bash
kubectl rollout restart -n tracing-sidecar deployment
```

Wait until the new pods run:

```bash
kubectl rollout status -n tracing-sidecar deployment
```

Then look at the pods:

```bash
kubectl get pod -n tracing-sidecar
```

All three should now show `2/2`: the application and its sidecar. If you still see old pods, wait a few seconds and try again:

```text
NAME                               READY   STATUS    RESTARTS   AGE
curl-67d4945db7-7wxvf              2/2     Running   0          27s
httpbin-6bc9c4f584-wkh4r           2/2     Running   0          27s
recommendations-7b9f8fbf99-xbpjj   2/2     Running   0          27s
```

Make the call again. The pod now has two containers, and `-c curl` picks ours:

```bash
kubectl exec -n tracing-sidecar deploy/curl -c curl -- curl -s http://recommendations:8000/
```

Still nothing:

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
kubectl exec -n tracing-sidecar deploy/curl -c curl -- curl -s http://recommendations:8000/
```

Now there is a `traceparent`. The sidecar of `curl` started the trace, and the one of `recommendations` added its own span:

```text
traceparent: 00-7af5fffd79c3dcbe96b6ee6a430d462d-3c53e0604dfa59d4-01
```

It has [four parts](https://www.w3.org/TR/trace-context/#traceparent-header-field-values), with a `-` between them: the version (`00`), the ID of the trace, the ID of the last span, and `01`. That last one says that this call is traced. It is `00` when it isn't.

Open Jaeger to see the trace. This command makes it available on your computer. It keeps running, so use a **second terminal**:

```bash
istioctl dashboard jaeger
```

It opens your browser on `http://localhost:16686`, and that page can't be found (a 404). The sample of Istio has Jaeger at another address, so go to `http://localhost:16686/jaeger/search`.

Choose `recommendations.tracing-sidecar` under **Service**, and click **Find Traces**. If it isn't in the list yet, wait a few seconds and reload the page: the sidecars don't send every span right away.

![The search page of Jaeger, with two traces of two spans each](images/broken-trace.png)

We made one call, and there are **two traces**, each with two spans. One is `curl` calling `recommendations`, the other is `recommendations` calling `httpbin`. Both took about a second, but nothing says that they have something to do with each other. When your users complain about `recommendations`, this doesn't tell you that `httpbin` is the slow one.

### Sidecar: a complete trace

Make `recommendations` pass on the headers. This changes the variable in its `Deployment`, so a new pod starts:

```bash
kubectl set env -n tracing-sidecar deployment/recommendations PASS_ON_TRACE_HEADERS=true
```

Wait until it runs:

```bash
kubectl rollout status -n tracing-sidecar deployment/recommendations
```

Make the same call:

```bash
kubectl exec -n tracing-sidecar deploy/curl -c curl -- curl -s http://recommendations:8000/
```

It has a new trace ID, the 32 characters after `00-`:

```text
traceparent: 00-8e51a7681049aedff35de58936bc55ed-3c1ad93fe1fe7ea7-01
```

Copy that ID, paste it in **Lookup by Trace ID** at the top of the page of Jaeger, and press Enter:

![One trace in Jaeger, with four spans from curl to httpbin](images/complete-trace.png)

Now there is **one trace with four spans**. Read it from top to bottom:

1. `curl`: its sidecar sends the call.
2. `recommendations`: its sidecar receives it.
3. `recommendations`: the same sidecar sends the call to `httpbin`.
4. `httpbin`: its sidecar receives it.

Each bar shows when a span started and how long it took. The last one is almost as long as the first, so nearly all the time went to `httpbin`. The small gap between the second and the third is the time that `recommendations` itself needed before it made its call.

### Sidecar: how many calls to trace

Every call through our three applications makes four spans, and each of them is sent to Jaeger and stored there. With 100 calls per second, that is 400 spans per second. So in production you usually trace only a part of the calls, which is called **sampling**.

Take the percentage out of the `Telemetry`, to see the default of Istio. The file stays as it is; this only changes the object in the cluster:

```bash
kubectl patch telemetry tracing -n tracing-sidecar --type merge -p "spec: {tracing: [{providers: [{name: jaeger}]}]}"
```

Wait a minute again, and make ten calls. `curl` makes one for every number between the brackets, and `-Z` makes them at the same time:

```bash
kubectl exec -n tracing-sidecar deploy/curl -c curl -- curl -s -Z "http://recommendations:8000/?call=[1-10]"
```

Most likely, all of them end in `00`, not traced. With 1%, about one in a hundred ends in `01`:

```text
traceparent: 00-a9715f1a2c4ed14a4a189561bda1c89b-a5f82df5f82b306d-00
traceparent: 00-58c4e10164c8d25243f1bc0baef30fef-88c0bec85d8b3942-00
traceparent: 00-d6f3c6b17aef20203ee921d139e61428-4dbf5b16bb045f94-00
traceparent: 00-8e5435e0045dd2e21d7f57d7a166b655-920132e3dbfa011b-00
traceparent: 00-b4003ac572d008d68fee15f1efea6e87-39d66425bb0b6376-00
traceparent: 00-3ae4b8c3d342e799903e3058fe7b9157-3205f31d388ff194-00
traceparent: 00-07b92bc4346e95ce42f1d4ca4034593c-af60ffd42118f903-00
traceparent: 00-9be550e455a57c9f365c41ee91f797c1-ef38e232698fbcdb-00
traceparent: 00-456d1ba87e4623671df659c3f7ca4065-c9f94062e0b76b43-00
traceparent: 00-68bebbf10ee9e569d8653f281df9ed59-84b4c4aeab31a0be-00
```

The calls still get a trace ID, but you won't find it in Jaeger. If you turn on tracing and see nothing there, look at this number first.

The first proxy decides whether a call is traced, and the others should follow, or you get half a trace. That decision isn't only in `traceparent`: the proxies of Istio read it from **`x-request-id`**. We made 100 calls with the percentage set to 50, once with all three headers passed on, and once with only `traceparent`:

| Passed on by `recommendations` | Traces with `recommendations` | With `httpbin` in it |
| --- | --- | --- |
| `traceparent`, `tracestate` and `x-request-id` | 53 | 53 |
| Only `traceparent` | 52 | 26 |

Without `x-request-id`, the sidecar of `recommendations` decides again for the call to `httpbin`, and half of the traces miss their end. At 100% you don't notice this, because every decision is a yes. So **pass on all three**, also when everything looks fine in your test environment.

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
kubectl apply -n tracing-ambient -f telemetry.yaml -f httpbin.yaml -f recommendations.yaml -f curl.yaml
```

Make `recommendations` pass on the headers here too:

```bash
kubectl set env -n tracing-ambient deployment/recommendations PASS_ON_TRACE_HEADERS=true
```

Wait until its new pod runs:

```bash
kubectl rollout status -n tracing-ambient deployment/recommendations
```

And check the others:

```bash
kubectl wait -n tracing-ambient --for=condition=Available deployment --all
```

It should print a line for each of the three:

```text
deployment.apps/curl condition met
deployment.apps/httpbin condition met
deployment.apps/recommendations condition met
```

Make the call:

```bash
kubectl exec -n tracing-ambient deploy/curl -- curl -s http://recommendations:8000/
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
Waiting for deployment "waypoint" rollout to finish: 0 of 1 updated replicas are available...
deployment "waypoint" successfully rolled out
```

Send the calls to all services in the namespace through the waypoint, with a label:

```bash
kubectl label namespace tracing-ambient istio.io/use-waypoint=waypoint
```

Wait ten seconds, and make the call again:

```bash
kubectl exec -n tracing-ambient deploy/curl -- curl -s http://recommendations:8000/
```

Now it is traced:

```text
traceparent: 00-a085f5b32a67f5e33fc55309bb7ec4ae-cac4e23450ac800c-01
```

Look up this trace ID in Jaeger. After a few seconds, it is there:

![One trace in Jaeger, with two spans from the waypoint](images/ambient-trace.png)

It is one trace again, but with **two spans instead of four**. The waypoint makes one span per call, where the two sidecars each made one. You still see that the time goes to `httpbin`. Two things are different:

* **The names** are those of the services that are called, with their full address: `httpbin.tracing-ambient.svc.cluster.local`. Search for that name in Jaeger, not for `httpbin.tracing-ambient`.
* **`curl` isn't in the trace.** The spans are named after who is called, so you don't see who made the first call.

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

Istio still has the provider in its configuration. The command of the local setup takes it out:

```bash
istioctl install --set profile=ambient --set meshConfig.accessLogFile=/dev/stdout -y
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how to send the traces of Istio to Jaeger, and why a trace breaks when an application doesn't pass on `traceparent`, `tracestate` and `x-request-id`. With sidecars, you get two spans for each call. In ambient mode, you need a waypoint, and get one. Istio traces 1% of the calls by default, and the percentage in the `Telemetry` decides how much you store.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
