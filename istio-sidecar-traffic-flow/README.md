# Istio Sidecar Traffic Flow Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-sidecar-traffic-flow/)._

This example follows one call between two applications in an [Istio](https://istio.io/) service mesh, step by step. Each application has a proxy next to it, the sidecar, and the call goes through both: out through the first one, and in through the second. We look at the network rules that catch the call, and then use four `istioctl` commands to read what the sidecars do with it: `listeners`, `routes`, `clusters` and `endpoints`.

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`), each with an Istio sidecar next to it. We print the network rules inside the `curl` pod, and then ask its sidecar where a call goes, one step at a time. Then we go to the other side, where the call arrives, and see how the sidecar of `httpbin` hands it to the application. At the end we break the call on purpose, and use the same four commands to find the step where it stops.

## What You Need

* About 21 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md). If you haven't added an application to the mesh before, start with the [sidecar hello world example](../istio-sidecar-hello-world/README.md).

## How Does a Sidecar Handle Traffic?

In sidecar mode, Istio puts a proxy in every pod: the sidecar, which is an [Envoy](https://www.envoyproxy.io/). All calls in and out of the application should go through it, so something has to **catch the call and hand it to the sidecar**. That is traffic interception.

Istio does it with the network rules of Linux, called [iptables](https://man7.org/linux/man-pages/man8/iptables.8.html). Every pod has a network of its own, with its own rules. Istio adds rules there that change the destination of a call: what goes out is sent to port 15001 of the pod, and what comes in to port 15006. Envoy [listens on both](https://istio.io/latest/docs/ops/deployment/application-requirements/#ports-used-by-istio).

From there on, Envoy decides. It works through [four kinds of configuration](https://www.envoyproxy.io/docs/envoy/latest/intro/life_of_a_request), always in the same order:

```mermaid
flowchart TB
    subgraph consumer["curl pod"]
        curl["curl"] --> rules1["network rules<br/>(catch the call)"]
        subgraph envoy1["sidecar (Envoy)"]
            listener1["listener<br/>(where it comes in)"] --> route1["route<br/>(which rule matches)"]
            route1 --> cluster1["cluster<br/>(which service)"]
            cluster1 --> endpoint1["endpoint<br/>(which pod)"]
        end
        rules1 --> listener1
    end
    subgraph provider["httpbin pod"]
        rules2["network rules<br/>(catch the call)"]
        subgraph envoy2["sidecar (Envoy)"]
            listener2["listener<br/>(where it comes in)"] --> route2["route<br/>(the same for every path)"]
            route2 --> cluster2["cluster<br/>(the application in this pod)"]
        end
        rules2 --> listener2
        cluster2 --> httpbin["httpbin"]
    end
    endpoint1 --> rules2
```

| Step | What it is | Kept up to date by |
| --- | --- | --- |
| 1. **Listener** | An address and a port where Envoy accepts calls | Listener Discovery Service (LDS) |
| 2. **Route** | A rule that looks at the host and the path of a call, and picks a cluster | Route Discovery Service (RDS) |
| 3. **Cluster** | A group of addresses that do the same work: usually a Kubernetes `Service` | Cluster Discovery Service (CDS) |
| 4. **Endpoint** | One address in that group: usually a pod | Endpoint Discovery Service (EDS) |

A cluster in Envoy has nothing to do with the Kubernetes cluster.

The sidecar of `httpbin` goes through the same steps, but it **has nothing left to choose**. Its route is the same for every path, and its cluster is the application in its own pod. So it needs no list of endpoints.

The last column is how the configuration gets to the sidecar. `istiod`, the control plane of Istio, sends it, and keeps it up to date when something changes in the mesh. Envoy has a [discovery service](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/operations/dynamic_configuration) for each step, and together they are called **xDS**. You will see these abbreviations in the documentation and the logs.

Istio has a command to show each of the four. Together they answer the question "where does my call go?".

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* kind 0.33

The example has one file per application, and one for the Istio rule:

```text
istio-sidecar-traffic-flow
├── curl.yaml
├── httpbin-virtual-service.yaml
├── httpbin.yaml
└── README.md
```

The applications are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository. The Istio documentation uses the same two in many of its tasks.

We first go through the files, and deploy them in [Run it](#run-it). They don't name a namespace: we choose that when we deploy them.

## Istio Setup

This example runs on the cluster of the [local setup example](../istio-local-setup/README.md), so follow that one first. Then check that Istio is running:

```bash
kubectl get pod -n istio-system
```

The output should look like this, with other letters and numbers at the end of the names:

```text
NAME                      READY   STATUS    RESTARTS   AGE
istio-cni-node-8tjmx      1/1     Running   0          24m
istio-cni-node-vphtx      1/1     Running   0          24m
istio-cni-node-xzlz7      1/1     Running   0          24m
istiod-59cf577bbb-ffc6g   1/1     Running   0          24m
ztunnel-8vgq4             1/1     Running   0          24m
ztunnel-cg86d             1/1     Running   0          24m
ztunnel-rj4jz             1/1     Running   0          24m
```

All pods should be `Running`. Two of them do the work in this example. `istio-cni-node` writes the network rules in a pod, and `istiod` sends the sidecars their configuration.

The local setup also turned on the [access log](https://istio.io/latest/docs/tasks/observability/logs/access-log/): every sidecar logs the calls it handles. We use that at the end.

## Define the Provider

The provider is [go-httpbin](https://github.com/mccutchen/go-httpbin), a small web server made for testing HTTP clients. We use its [`/hostname`](https://httpbingo.org/#ENDPOINTS) endpoint, which answers with the name of the machine it runs on. In Kubernetes, that is the name of the pod.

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
    port: 80
    targetPort: 8080
  selector:
    app: httpbin
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: httpbin
spec:
  replicas: 2
  selector:
    matchLabels:
      app: httpbin
  template:
    metadata:
      labels:
        app: httpbin
    spec:
      serviceAccountName: httpbin
      containers:
      - name: httpbin
        image: docker.io/mccutchen/go-httpbin:v2.15.0
        env:
        - name: USE_REAL_HOSTNAME
          value: "true"
        ports:
        - containerPort: 8080
```

This is plain Kubernetes: nothing in the file mentions Istio. Three things to notice, as they come back later:

* **`port: 80`** is the port of the `Service`, the one that the consumer calls. **`targetPort: 8080`** is the port of the pod, where the application listens.
* **`replicas: 2`** starts two pods, so there is something to choose from.
* **`USE_REAL_HOSTNAME`** makes `/hostname` answer with the real name. By default, go-httpbin hides it.

## Define the Consumer

The consumer is a pod with the `curl` command in it. It sleeps, so that the pod keeps running and we can call `httpbin` from inside it.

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

It has no `Service`, because nobody calls it.

## Define the Route

The last file is the only Istio one: a [`VirtualService`](https://istio.io/latest/docs/reference/config/networking/virtual-service/), which holds rules for the calls to a host. We want to call `/hello`, a path that `httpbin` doesn't have. So the first rule changes it to `/hostname`:

```yaml
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata:
  name: httpbin
spec:
  hosts:
  - httpbin
  http:
  - name: to-hostname
    match:
    - uri:
        exact: /hello
    rewrite:
      uri: /hostname
    route:
    - destination:
        host: httpbin
  - name: other-paths
    route:
    - destination:
        host: httpbin
```

* **`hosts`** says which calls the rules are for: the ones to our `Service`, `httpbin`.
* **`to-hostname`** matches the path `/hello`, and rewrites it.
* **`other-paths`** has no `match`, so it takes everything else. That is why it comes last: the first rule that matches is the one that is used.

The names of the two rules are optional. We add them because Envoy writes them in its log.

## How it works

This diagram shows the call to `/hello` in [Run it](#run-it), with everything in place: both pods have a sidecar, and the route is there. The numbers are ports.

```mermaid
sequenceDiagram
    box curl pod
        participant C as curl
        participant R1 as network rules
        participant P1 as sidecar
    end
    box httpbin pod
        participant R2 as network rules
        participant P2 as sidecar
        participant H as httpbin
    end
    C->>R1: GET /hello, to the Service, port 80
    R1->>P1: sent to 15001 instead
    Note over P1: listener: port 80<br/>route: /hello becomes /hostname<br/>cluster: httpbin<br/>endpoint: one of the two pods
    P1->>R1: GET /hostname, to that pod, port 8080
    Note over R1: comes from the sidecar<br/>(user 1337): let it through
    R1->>R2: encrypted (mutual TLS)
    R2->>P2: sent to 15006 instead
    Note over P2: listener: port 15006<br/>route: the same for every path<br/>cluster: httpbin in this pod
    P2->>R2: GET /hostname, to httpbin, port 8080
    Note over R2: comes from the sidecar<br/>(127.0.0.6): let it through
    R2->>H: GET /hostname, port 8080
    H-->>C: 200, back through both sidecars
```

Each sidecar also makes a call of its own, and that one passes the same network rules. If they caught it too, it would go round in circles. So there are two rules that let it through:

* **On the side of `curl`**, the sidecar calls another pod. The rules recognise it by the user it runs as, which has the number [1337](https://istio.io/latest/docs/ops/deployment/application-requirements/#pod-requirements).
* **On the side of `httpbin`**, the sidecar calls the application in its own pod. The rules recognise it by the address it calls from, [`127.0.0.6`](https://github.com/istio/istio/blob/1.32.2/tools/istio-iptables/pkg/capture/run.go#L306-L308).

## Run it

Run the commands in the folder of this example. If you are still in the folder of another example, go there with:

```bash
cd ../istio-sidecar-traffic-flow
```

### Without the mesh

Create a namespace for this example. It keeps our applications apart from everything else on the cluster:

```bash
kubectl create namespace traffic-flow
```

If it already exists, you still have the ambient example running: [clean that up](../istio-ambient-traffic-flow/README.md#clean-up) first.

Deploy both applications in it. The `-n` option is short for `--namespace`, and says which namespace a command is for:

```bash
kubectl apply -n traffic-flow -f httpbin.yaml -f curl.yaml
```

Then look at the pods. If they aren't `Running` yet, wait a few seconds and try again:

```bash
kubectl get pod -n traffic-flow
```

You should see three pods, with one container each:

```text
NAME                      READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-t2s6d      1/1     Running   0          12s
httpbin-6d957cd7f-52fg9   1/1     Running   0          12s
httpbin-6d957cd7f-mfxkm   1/1     Running   0          12s
```

Make the first call, from the consumer to the provider. With `kubectl exec` we run a command inside a pod: here, the `curl` command in the `curl` pod. The `-s` option hides the progress meter:

```bash
kubectl exec -n traffic-flow deploy/curl -- curl -s http://httpbin/hostname
```

One of the two `httpbin` pods should answer with its name:

```text
{
  "hostname": "httpbin-6d957cd7f-mfxkm"
}
```

We called the `Service`, and [Kubernetes picked the pod](https://kubernetes.io/docs/reference/networking/virtual-ips/). With the mesh, the sidecar does that instead.

For that, the call first has to get to the sidecar, with the network rules in the pod itself. We didn't add the pod to the mesh yet, so they shouldn't be there. Our `curl` image doesn't have the tool to check that, so we add a [temporary container](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/#ephemeral-container) to the running pod with `kubectl debug`. It shares the network of the pod, so it sees the same rules:

```bash
kubectl debug -n traffic-flow $(kubectl get pod -n traffic-flow -l app=curl -o name) --image=docker.io/istio/proxyv2:1.32.2 --profile=netadmin -c rules -- iptables-save -t nat
```

* **The part in `$( )`** looks up the name of the pod, because `kubectl debug` can't find it through the `Deployment`.
* **`--image`** is Istio's own proxy image, only because it has `iptables` in it.
* **`--profile=netadmin`** gives the container permission to read the network rules.
* **`-c rules`** is the name of the temporary container.
* **`iptables-save -t nat`** prints the rules that can change the destination of a call.

This starts the container, and shows nothing yet. What it printed is in its log:

```bash
kubectl logs -n traffic-flow deploy/curl -c rules
```

If it says that the container is "waiting to start", the image is still downloading, which can take a minute the first time. Try again after that. There should be no rules at all, only four empty lists:

```text
# Generated by iptables-save v1.8.10 (nf_tables) on Tue Dec 29 19:58:10 2026
*nat
:PREROUTING ACCEPT [0:0]
:INPUT ACCEPT [0:0]
:OUTPUT ACCEPT [0:0]
:POSTROUTING ACCEPT [0:0]
COMMIT
# Completed on Tue Dec 29 19:58:10 2026
```

### With the mesh

A label on the namespace tells Istio to add a sidecar to its new pods:

```bash
kubectl label namespace traffic-flow istio-injection=enabled
```

The pods that are already running don't change. So restart both applications, and Kubernetes replaces their pods:

```bash
kubectl rollout restart -n traffic-flow deployment/httpbin deployment/curl
```

Look at the pods again:

```bash
kubectl get pod -n traffic-flow
```

All pods should now show `2/2`, the application and its sidecar. The old ones can stay in the list for up to half a minute:

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-78769bb684-bdkvf      2/2     Running   0          12s
httpbin-548cc694cd-8rwgk   2/2     Running   0          12s
httpbin-548cc694cd-zwbs7   2/2     Running   0          10s
```

Make the same call again:

```bash
kubectl exec -n traffic-flow deploy/curl -- curl -s http://httpbin/hostname
```

It should still work, with an answer from one of the new pods:

```text
{
  "hostname": "httpbin-548cc694cd-zwbs7"
}
```

### The rules that catch the call

Print the network rules once more. The pod is a new one, so it needs a temporary container again:

```bash
kubectl debug -n traffic-flow $(kubectl get pod -n traffic-flow -l app=curl -o name) --image=docker.io/istio/proxyv2:1.32.2 --profile=netadmin -c rules -- iptables-save -t nat
```

Then read its log:

```bash
kubectl logs -n traffic-flow deploy/curl -c rules
```

This time there should be a lot of them. These are the ones that matter here:

```text
-A PREROUTING -p tcp -j ISTIO_INBOUND
-A OUTPUT -j ISTIO_OUTPUT
-A ISTIO_INBOUND -p tcp -j ISTIO_IN_REDIRECT
-A ISTIO_IN_REDIRECT -p tcp -j REDIRECT --to-ports 15006
-A ISTIO_OUTPUT -s 127.0.0.6/32 -o lo -j RETURN
-A ISTIO_OUTPUT -m owner --uid-owner 1337 -j RETURN
-A ISTIO_OUTPUT -j ISTIO_REDIRECT
-A ISTIO_REDIRECT -p tcp -j REDIRECT --to-ports 15001
```

Each line that starts with `-A` is a rule, and `-j` says where to go next: to another list of rules, or to a port. So read them as a path:

* **A call out** starts at `OUTPUT`, goes to `ISTIO_OUTPUT`, on to `ISTIO_REDIRECT`, and ends at port **15001**.
* **A call in** starts at `PREROUTING`, goes to `ISTIO_INBOUND`, on to `ISTIO_IN_REDIRECT`, and ends at port **15006**.
* **A call from the sidecar to another pod** matches `--uid-owner 1337`. `RETURN` means: stop here, and change nothing.
* **A call from the sidecar to the application in its own pod** matches `-s 127.0.0.6/32 -o lo`: it comes from that address, and stays inside the pod. We need this one when the call arrives at `httpbin`.

> [!NOTE]
> On our cluster, `istio-cni-node` writes these rules. An Istio without it adds a container called `istio-init` to every pod, which [does the same](https://istio.io/latest/docs/setup/additional-setup/cni/#using-the-init-container-without-the-istio-cni-node-agent) before the application starts.

### Listener: where the call comes in

The rules sent the call to port 15001. In the sidecar, it then goes through **two listeners**. The first one takes every call that goes out, and hands it to the second one, which is for the port that the call was going to:

```mermaid
flowchart TB
    call["call to httpbin, port 80"] --> first["listener on port 15001<br/>(asks Linux where the call was going)"]
    first --> known{"is there a listener for<br/>that address and port?"}
    known -->|yes| second["listener on port 80"]
    known -->|no| pass["PassthroughCluster<br/>(sends it on to where it was going)"]
    second --> http{"is it plain HTTP?"}
    http -->|yes| route["route 80<br/>(the next step)"]
    http -->|no| pass
```

Our call takes the path with "yes" twice. To see both listeners, we ask the sidecar of `curl`, with [`istioctl proxy-config`](https://istio.io/latest/docs/reference/commands/istioctl/#istioctl-proxy-config). First, the one on port 15001:

```bash
istioctl proxy-config listeners deploy/curl -n traffic-flow --port 15001
```

The output should look like this:

```text
ADDRESSES PORT  MATCH         DESTINATION
0.0.0.0   15001 ALL           PassthroughCluster
0.0.0.0   15001 Addr: *:15001 Non-HTTP/Non-TCP
```

These two lines are only for calls that it doesn't hand over:

* **`ALL`** is for calls without a second listener, for example straight to a pod on port 8080. `PassthroughCluster` sends them on to where they were going.
* **`Addr: *:15001`** is for calls made directly to port 15001. Nobody should do that, so they are blocked.

You don't see the handing over itself here. It's a setting of the listener, [`useOriginalDst`](https://www.envoyproxy.io/docs/envoy/latest/api-v3/config/listener/v3/listener.proto#envoy-v3-api-field-config-listener-v3-listener-use-original-dst), which shows up when you add `-o json` to the command.

Our call was going to port 80 of the `Service`, so the second listener is the one for port 80:

```bash
istioctl proxy-config listeners deploy/curl -n traffic-flow --port 80
```

There should be one, with two lines. Its address is `0.0.0.0`, which means any address, so only the port matters here:

```text
ADDRESSES PORT MATCH                                DESTINATION
0.0.0.0   80   Trans: raw_buffer; App: http/1.1,h2c Route: 80
0.0.0.0   80   ALL                                  PassthroughCluster
```

* **`Trans: raw_buffer; App: http/1.1,h2c`** is for plain HTTP, which is what `curl` sends. It goes to `Route: 80`, so the next step is the route with the name `80`.
* **`ALL`** is for everything else on this port, such as calls that are already encrypted. They go on to where they were going.

### Route: which rule matches

Ask for that route:

```bash
istioctl proxy-config routes deploy/curl -n traffic-flow --name 80
```

There should be one line, for our `Service`:

```text
NAME     VHOST NAME                                    DOMAINS                                                          MATCH     VIRTUAL SERVICE
80       httpbin.traffic-flow.svc.cluster.local:80     httpbin.traffic-flow.svc.cluster.local., httpbin + 2 more...     /*        
```

* **`DOMAINS`** are the host names that this route is for. We called `httpbin`, and that is one of them.
* **`MATCH`** is the path. `/*` means every path, so all calls go the same way.
* **`VIRTUAL SERVICE`** is empty, because we didn't add one yet.

Nobody wrote this route: istiod made it from the `Service`. To see it change, first call the path that `httpbin` doesn't have. The `-i` option also shows the status of the response:

```bash
kubectl exec -n traffic-flow deploy/curl -- curl -s -i http://httpbin/hello
```

It should fail with a 404:

```text
HTTP/1.1 404 Not Found
access-control-allow-credentials: true
access-control-allow-origin: *
content-type: text/plain; charset=utf-8
x-content-type-options: nosniff
date: Tue, 29 Dec 2026 20:00:24 GMT
content-length: 19
x-envoy-upstream-service-time: 5
server: envoy

404 page not found
```

Now add the `VirtualService`, which rewrites that path:

```bash
kubectl apply -n traffic-flow -f httpbin-virtual-service.yaml
```

Make the same call again:

```bash
kubectl exec -n traffic-flow deploy/curl -- curl -s http://httpbin/hello
```

This time, you should get the name of a pod:

```text
{
  "hostname": "httpbin-548cc694cd-zwbs7"
}
```

Then look at the route again:

```bash
istioctl proxy-config routes deploy/curl -n traffic-flow --name 80
```

It should have two lines now, one for each rule in our file:

```text
NAME     VHOST NAME                                    DOMAINS                                                          MATCH      VIRTUAL SERVICE
80       httpbin.traffic-flow.svc.cluster.local:80     httpbin.traffic-flow.svc.cluster.local., httpbin + 2 more...     /hello     httpbin.traffic-flow
80       httpbin.traffic-flow.svc.cluster.local:80     httpbin.traffic-flow.svc.cluster.local., httpbin + 2 more...     /*         httpbin.traffic-flow
```

Envoy tries them from top to bottom, and takes the first one that matches. That is [the order of the rules in our file](https://istio.io/latest/docs/concepts/traffic-management/#routing-rule-precedence), so the order matters: with `other-paths` first, `to-hostname` would never be used, and `/hello` would give a 404 again. The last column says which `VirtualService` a rule comes from: the one called `httpbin`, in the namespace `traffic-flow`. This is how you check that a `VirtualService` arrived at the sidecar, and isn't only stored in Kubernetes.

### Cluster: which service

Both rules send the call to the same place: the host `httpbin`. For Envoy, that is a cluster. Look it up by the full name of the `Service`:

```bash
istioctl proxy-config clusters deploy/curl -n traffic-flow --fqdn httpbin.traffic-flow.svc.cluster.local
```

There should be one:

```text
SERVICE FQDN                               PORT     SUBSET     DIRECTION     TYPE     DESTINATION RULE
httpbin.traffic-flow.svc.cluster.local     80       -          outbound      EDS      
```

`outbound` means that it's for calls out of this pod. The type, `EDS`, stands for Endpoint Discovery Service: the cluster doesn't hold the addresses itself, but gets them from istiod, which keeps them up to date.

Envoy puts these columns together in one name, separated by `|`: direction, port, subset and host. Our cluster has no subset, so that part is empty: `outbound|80||httpbin.traffic-flow.svc.cluster.local`.

### Endpoint: which pod

With that name, ask for the addresses in the cluster. Keep the quotes, because `|` means something else to your terminal:

```bash
istioctl proxy-config endpoints deploy/curl -n traffic-flow --cluster "outbound|80||httpbin.traffic-flow.svc.cluster.local"
```

There should be two:

```text
ENDPOINT             STATUS      OUTLIER CHECK     CLUSTER
10.244.1.12:8080     HEALTHY     OK                outbound|80||httpbin.traffic-flow.svc.cluster.local
10.244.2.12:8080     HEALTHY     OK                outbound|80||httpbin.traffic-flow.svc.cluster.local
```

Each line is a pod: its IP address, and port 8080, the `targetPort`. Kubernetes keeps [the same list](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/) for every `Service`, so you can compare the two:

```bash
kubectl get endpointslice -n traffic-flow
```

The addresses should be the same:

```text
NAME            ADDRESSTYPE   PORTS   ENDPOINTS                 AGE
httpbin-92sm2   IPv4          8080    10.244.2.12,10.244.1.12   4m15s
```

Envoy picks one of them for each call, which Kubernetes did before we added the mesh. So the call now leaves the sidecar with the address of **a pod**, and no longer with the one of the `Service`.

### The other side

The call now arrives at one of the `httpbin` pods. The same rules are there, and this time the one for calls in applies: it goes to port 15006. Look at that listener, in the sidecar of `httpbin`:

```bash
istioctl proxy-config listeners deploy/httpbin -n traffic-flow --port 15006
```

It should have more lines than the ones before, because it takes every call that comes in:

```text
ADDRESSES PORT  MATCH                                                                                           DESTINATION
0.0.0.0   15006 Addr: *:15006                                                                                   Non-HTTP/Non-TCP
0.0.0.0   15006 Trans: tls; App: istio-http/1.0,istio-http/1.1,istio-h2                                         InboundPassthroughCluster
0.0.0.0   15006 Trans: raw_buffer; App: http/1.1,h2c                                                            InboundPassthroughCluster
0.0.0.0   15006 Trans: tls; App: TCP TLS                                                                        InboundPassthroughCluster
0.0.0.0   15006 Trans: raw_buffer                                                                               InboundPassthroughCluster
0.0.0.0   15006 Trans: tls                                                                                      InboundPassthroughCluster
0.0.0.0   15006 Trans: tls; App: istio,istio-peer-exchange,istio-http/1.0,istio-http/1.1,istio-h2; Addr: *:8080 Cluster: inbound|8080||
0.0.0.0   15006 Trans: raw_buffer; Addr: *:8080                                                                 Cluster: inbound|8080||
```

Most lines are for ports that Istio doesn't know from a `Service`. The last two are for port 8080, where our application listens:

* **`Trans: tls`** takes our call, as the sidecar of `curl` encrypted it.
* **`Trans: raw_buffer`** is for calls that aren't encrypted, for example from a pod without a sidecar.

Encrypted or not, both send the call to the same place: the cluster `inbound|8080||`. That is the application in this pod, on port 8080.

So on this side, we don't have to look at the other steps. The route is the same for every path, and `istioctl` leaves it out here. And there are no endpoints to choose from, as there is only one application in the pod.

On its way to the application, the call passes the network rules once more. It comes from `127.0.0.6` now, so they let it through, and don't send it to the sidecar again. That is where the call ends: `httpbin` gets it, and answers.

### Find a broken call

Now we use the same steps to find a problem. Stop all `httpbin` pods:

```bash
kubectl scale -n traffic-flow deployment/httpbin --replicas=0
```

Check that only `curl` is left:

```bash
kubectl get pod -n traffic-flow
```

If you still see others, wait a few seconds and try again:

```text
NAME                    READY   STATUS    RESTARTS   AGE
curl-78769bb684-bdkvf   2/2     Running   0          3m26s
```

Then make the call:

```bash
kubectl exec -n traffic-flow deploy/curl -- curl -s -i http://httpbin/hello
```

It should fail with a 503:

```text
HTTP/1.1 503 Service Unavailable
content-length: 19
content-type: text/plain
date: Tue, 29 Dec 2026 20:02:25 GMT
server: envoy

no healthy upstream
```

There is no application left that could send this answer. It comes from the sidecar of `curl` itself: `no healthy upstream` means that it has nowhere to send the call. To see why, follow the call again. The listener for port 80 is still there:

```bash
istioctl proxy-config listeners deploy/curl -n traffic-flow --port 80
```

It should be the same as before:

```text
ADDRESSES PORT MATCH                                DESTINATION
0.0.0.0   80   Trans: raw_buffer; App: http/1.1,h2c Route: 80
0.0.0.0   80   ALL                                  PassthroughCluster
```

So is the route:

```bash
istioctl proxy-config routes deploy/curl -n traffic-flow --name 80
```

It should still have both rules:

```text
NAME     VHOST NAME                                    DOMAINS                                                          MATCH      VIRTUAL SERVICE
80       httpbin.traffic-flow.svc.cluster.local:80     httpbin.traffic-flow.svc.cluster.local., httpbin + 2 more...     /hello     httpbin.traffic-flow
80       httpbin.traffic-flow.svc.cluster.local:80     httpbin.traffic-flow.svc.cluster.local., httpbin + 2 more...     /*         httpbin.traffic-flow
```

And the cluster, as the `Service` still exists:

```bash
istioctl proxy-config clusters deploy/curl -n traffic-flow --fqdn httpbin.traffic-flow.svc.cluster.local
```

Nothing should have changed here either:

```text
SERVICE FQDN                               PORT     SUBSET     DIRECTION     TYPE     DESTINATION RULE
httpbin.traffic-flow.svc.cluster.local     80       -          outbound      EDS      
```

That leaves the endpoints:

```bash
istioctl proxy-config endpoints deploy/curl -n traffic-flow --cluster "outbound|80||httpbin.traffic-flow.svc.cluster.local"
```

This should be an empty list, and that is the problem:

```text
ENDPOINT     STATUS     OUTLIER CHECK     CLUSTER
```

The log of the sidecar tells the same story in one line:

```bash
kubectl logs -n traffic-flow deploy/curl -c istio-proxy --tail=1
```

It should be about our last call. If it isn't, wait a few seconds and try again:

```text
[2026-12-29T20:02:25.960Z] "GET /hello HTTP/1.1" 503 UH no_healthy_upstream - "-" 0 19 0 - "-" "curl/8.16.0" "f8ae96f4-1820-4325-99a9-4a17881eb79d" "httpbin" "-" outbound|80||httpbin.traffic-flow.svc.cluster.local - 10.96.228.95:80 10.244.2.13:43656 - to-hostname
```

You can find every step in it:

| In the log | Step |
| --- | --- |
| `10.96.228.95:80` | where `curl` was going: the `Service` |
| `to-hostname` | the route: our first rule |
| `outbound\|80\|\|httpbin.traffic-flow.svc.cluster.local` | the cluster |
| `"-"`, right before the cluster | the endpoint: none |
| `503 UH` | the result. [`UH`](https://www.envoyproxy.io/docs/envoy/latest/configuration/advanced/substitution_formatter#config-access-log-format-response-flags) stands for "no healthy upstream" |

So the log says at which step a call stopped, and `istioctl proxy-config` shows what the sidecar knows about that step. Start the pods again:

```bash
kubectl scale -n traffic-flow deployment/httpbin --replicas=2
```

Wait until they are ready:

```bash
kubectl rollout status -n traffic-flow deployment/httpbin
```

It should end with this line:

```text
deployment "httpbin" successfully rolled out
```

Then make the call one last time:

```bash
kubectl exec -n traffic-flow deploy/curl -- curl -s http://httpbin/hello
```

It should work again, with the name of a new pod:

```text
{
  "hostname": "httpbin-548cc694cd-b4bmx"
}
```

### Clean up

Delete the namespace, with everything in it, and keep the cluster with Istio:

```bash
kubectl delete namespace traffic-flow
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how network rules hand a call to the sidecars on both sides, and how to follow it with `istioctl proxy-config`. In the sidecar of the consumer, that is the listener where the call comes in, the route that matches, the cluster it goes to, and the endpoint that answers. In the sidecar of the provider, the listener already shows that the call goes to the application in the same pod. When a call fails, the same four commands show you at which step it stops.

In ambient mode, there are no sidecars. The network rules hand the call to ztunnel instead, a proxy that all pods on a node share. The [ambient traffic flow example](../istio-ambient-traffic-flow/README.md) follows the same call there, so you can compare both modes.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
