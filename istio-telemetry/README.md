# Istio Telemetry Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-telemetry/)._

This example shows how to decide what the proxies of [Istio](https://istio.io/) record about your calls, with the `Telemetry` object. We set a default for the whole mesh, change it for one namespace and for one application, and see what happens when two of these objects meet.

> [!NOTE]
> This tutorial is a draft. The files are complete, and the steps of [Run it](#run-it) still have to be recorded.

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`). We add a [`Telemetry`](https://istio.io/latest/docs/reference/config/telemetry/) on three levels: an Istio object that says which metrics, access logs and traces the proxies make. After each one, we make the same two calls, and look at what was recorded.

## What You Need

* About 6 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md). If you haven't added an application to the mesh before, start with the [sidecar](../istio-sidecar-hello-world/README.md) or the [ambient](../istio-ambient-hello-world/README.md) hello world example.

## How Does a Telemetry Work?

A `Telemetry` has three parts, and you only write the ones that you want to change: `metrics`, `accessLogging` and `tracing`. **Where you create it decides which proxies it is for**:

| Level | Where you create it | For |
| --- | --- | --- |
| **Mesh** | In `istio-system`, without a `selector` | Every sidecar, gateway and waypoint |
| **Namespace** | In the namespace, without a `selector` | The proxies in that namespace |
| **Application** | In the namespace, with a `selector`, or with `targetRefs` for a waypoint | The proxy of that application |

```mermaid
flowchart TD
    mesh["Mesh: log only the errors"] --> namespace["Namespace: count the method too"]
    namespace --> httpbin["httpbin: log every call"]
    namespace --> curl["curl: nothing of its own"]
```

A lower level **inherits what it doesn't mention**, and wins when it does. In our example, `httpbin` logs every call, and still counts the method, because its own object says nothing about metrics. `curl` has no object of its own, so it logs only the errors.

Each level has room for one object per application. We show what happens with a second one.

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* Gateway API 1.7
* kind 0.33

The example has one file per application, and one per object for the mesh:

```text
istio-telemetry
├── curl.yaml
├── httpbin-telemetry.yaml
├── httpbin-waypoint-telemetry.yaml
├── httpbin.yaml
├── mesh-telemetry.yaml
├── namespace-telemetry.yaml
├── second-telemetry.yaml
├── waypoint.yaml
└── README.md
```

The applications are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository.

We first go through the files, and deploy them in [Run it](#run-it). They don't name a namespace: we choose that when we deploy them.

## Istio Setup

This example runs on the cluster of the [local setup example](../istio-local-setup/README.md), so follow that one first. It turns the access log on for the whole mesh, with an option of `istioctl install`: `meshConfig.accessLogFile=/dev/stdout`. So at the start, the sidecars log every call.

## Define the Provider

The provider is `httpbin`, a small web server that answers with the status code you ask for:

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

## Define the Consumer

The consumer is a pod with `curl`, that we make the calls from:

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

## Define the Default for the Mesh

The first `Telemetry` goes in `istio-system`, so it is for every sidecar, gateway and waypoint. It keeps only the calls that go wrong in the access log:

```yaml
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata:
  name: mesh-default
spec:
  accessLogging:
  - providers:
    - name: envoy
    filter:
      expression: response.code >= 400
```

* **`providers`** says where the log goes. `envoy` is built in, and writes to the output of the proxy.
* **`filter`** has a condition. Only calls that match it get a line.

## Define a Change for One Namespace

The second one goes in the namespace of our applications. It adds a label to a metric:

```yaml
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata:
  name: namespace-default
spec:
  metrics:
  - providers:
    - name: prometheus
    overrides:
    - match:
        metric: REQUEST_COUNT
      tagOverrides:
        request_method:
          value: request.method
```

* **`match`** picks the metric. `REQUEST_COUNT` is the name of `istio_requests_total` in this object.
* **`tagOverrides`** adds or changes labels. Ours is called `request_method`, and its value comes from the request.

> [!WARNING]
> For every new combination of labels, the proxy starts a new counter. The method has only a few values. Don't do this with the path when it has an ID in it: every ID then gets counters of its own.

## Define a Change for One Application

The third one is only for `httpbin`. It logs every call again:

```yaml
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata:
  name: httpbin
spec:
  selector:
    matchLabels:
      app: httpbin
  accessLogging:
  - providers:
    - name: envoy
```

* **`selector`** picks the pods by their label.
* There is no `filter`, so the one of the mesh no longer counts here.

## Define the Waypoint and Its Telemetry

The next two files are for ambient mode. A [waypoint](https://istio.io/latest/docs/ambient/usage/waypoint/) is the proxy that reads HTTP there:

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

A waypoint ignores a `Telemetry` with a `selector`. It needs **`targetRefs`**, which refers to the `Service`:

```yaml
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata:
  name: httpbin-waypoint
spec:
  targetRefs:
  - group: ""
    kind: Service
    name: httpbin
  accessLogging:
  - providers:
    - name: envoy
```

## Define One Too Many

The last file is the mistake. It is a second `Telemetry` for the whole namespace, and should turn the access log off:

```yaml
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata:
  name: no-access-logs
spec:
  accessLogging:
  - disabled: true
```

Istio only uses the oldest one of the two. This one has no effect.

## Run it

These are the steps to record, each followed by the same two calls, to `/status/200` and `/status/404`:

1. **Sidecar, no `Telemetry`:** both sidecars log both calls.
2. **The default for the mesh:** both log only the 404.
3. **The change for the namespace:** still only the 404, and `istio_requests_total` has the label `request_method`.
4. **One too many:** the 404 is still in the log. `kubectl` said nothing, and `istioctl analyze` reports `IST0160`.
5. **Without the second one, and with the change for `httpbin`:** its sidecar logs both calls, and the one of `curl` only the 404.
6. **Ambient, with a waypoint:** the object with a `selector` changes nothing, and the one with `targetRefs` does.
7. **Clean up:** the `Telemetry` in `istio-system` too, as it isn't in the namespaces of the example.
