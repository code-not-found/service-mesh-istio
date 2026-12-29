# Istio Sidecar Traffic Interception Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-sidecar-traffic-interception/)._

This example follows one call through an [Istio](https://istio.io/) sidecar, step by step. One application calls another, and never finds out that a proxy sits in between. We look at the network rules that catch the call, and then use four `istioctl` commands to read what the proxy does with it: `listeners`, `routes`, `clusters` and `endpoints`.

## What You Will Build

A small web shop on the cluster of the [local setup example](../istio-local-setup/README.md): a `shop` that calls `recommendations`, each with an Istio sidecar next to it. We print the network rules inside the pod of the shop, and then ask its sidecar where a call goes, one step at a time. At the end we break the call on purpose, and use the same four commands to find the step where it stops.

## What You Need

* About 18 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md). If you haven't added an application to the mesh before, start with the [sidecar hello world example](../istio-sidecar-hello-world/README.md).

## What is Traffic Interception?

In sidecar mode, Istio puts a proxy in every pod: the sidecar, which is an [Envoy](https://www.envoyproxy.io/). All calls in and out of the application should go through it, but the application doesn't know that. It calls `http://recommendations`, as it always did. So something has to **catch the call and hand it to the sidecar**. That is traffic interception.

Istio does it with the network rules of Linux, called [iptables](https://man7.org/linux/man-pages/man8/iptables.8.html). Every pod has a network of its own, with its own rules. Istio adds rules there that change the destination of a call: what goes out is sent to port 15001 of the pod, and what comes in to port 15006. Envoy [listens on both](https://istio.io/latest/docs/ops/deployment/application-requirements/#ports-used-by-istio).

From there on, Envoy decides. It works through [four kinds of configuration](https://www.envoyproxy.io/docs/envoy/latest/intro/life_of_a_request), always in the same order:

```mermaid
flowchart LR
    call(["a call"]) --> rules["network rules<br/>catch it"]
    subgraph envoy["Envoy"]
        listener["listener<br/>where it comes in"] --> route["route<br/>which rule matches"]
        route --> cluster["cluster<br/>which service"]
        cluster --> endpoint["endpoint<br/>which pod"]
    end
    rules --> listener
    endpoint --> pod(["the other pod"])
```

* A **listener** is an address and a port where Envoy accepts calls.
* A **route** looks at the host and the path of a call, and picks a cluster.
* A **cluster** is a group of addresses that do the same work. For Istio, that is usually a Kubernetes `Service`. It has nothing to do with the Kubernetes cluster.
* An **endpoint** is one address in that group: usually a pod.

Istio has a command to show each of them. Together they answer the question "where does my call go?".

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* kind 0.33

The example has one file per application, and one for the Istio rule:

```text
istio-sidecar-traffic-interception
├── README.md
├── recommendations-virtual-service.yaml
├── recommendations.yaml
└── shop.yaml
```

The applications are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository. We only gave them other names: `curl` plays the shop, and `httpbin` its recommendations.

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

All pods should be `Running`. Two of them do the work in this example. `istio-cni-node` writes the network rules in a pod, and `istiod` sends the sidecars their configuration. `ztunnel` is only for ambient mode.

The local setup also turned on the [access log](https://istio.io/latest/docs/tasks/observability/logs/access-log/): every sidecar logs the calls it handles. We use that at the end.

## Define the Recommendations

The service that gets called is [go-httpbin](https://github.com/mccutchen/go-httpbin), a small web server made for testing HTTP clients. We use its `/hostname` endpoint, which answers with the name of the machine it runs on. In Kubernetes, that is the name of the pod.

```yaml
# Based on Istio's httpbin sample (Apache License 2.0):
# https://github.com/istio/istio/tree/1.32.2/samples/httpbin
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
    port: 80
    targetPort: 8080
  selector:
    app: recommendations
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: recommendations
spec:
  replicas: 2
  selector:
    matchLabels:
      app: recommendations
  template:
    metadata:
      labels:
        app: recommendations
    spec:
      serviceAccountName: recommendations
      containers:
      - name: recommendations
        image: docker.io/mccutchen/go-httpbin:v2.15.0
        env:
        - name: USE_REAL_HOSTNAME
          value: "true"
        ports:
        - containerPort: 8080
```

This is plain Kubernetes: nothing in the file mentions Istio. Three things to notice, as they come back later:

* **`port: 80`** is the port of the `Service`, the one that the shop calls. **`targetPort: 8080`** is the port of the pod, where the application listens.
* **`replicas: 2`** starts two pods, so there is something to choose from.
* **`USE_REAL_HOSTNAME`** makes `/hostname` answer with the real name. By default, go-httpbin hides it.

## Define the Shop

The shop is a pod with the `curl` command in it. It sleeps, so that the pod keeps running and we can make calls from inside it.

```yaml
# Based on Istio's curl sample (Apache License 2.0):
# https://github.com/istio/istio/tree/1.32.2/samples/curl
apiVersion: v1
kind: ServiceAccount
metadata:
  name: shop
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: shop
spec:
  replicas: 1
  selector:
    matchLabels:
      app: shop
  template:
    metadata:
      labels:
        app: shop
    spec:
      terminationGracePeriodSeconds: 0
      serviceAccountName: shop
      containers:
      - name: shop
        image: docker.io/curlimages/curl:8.16.0
        command: ["/bin/sleep", "infinity"]
```

It has no `Service`, because nobody calls it.

## Define the Route

The last file is the only Istio one: a [`VirtualService`](https://istio.io/latest/docs/reference/config/networking/virtual-service/), which holds rules for the calls to a host. The shop wants to call `/recommendations`, a path that go-httpbin doesn't have. So the first rule changes it to `/hostname`:

```yaml
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata:
  name: recommendations
spec:
  hosts:
  - recommendations
  http:
  - name: to-hostname
    match:
    - uri:
        exact: /recommendations
    rewrite:
      uri: /hostname
    route:
    - destination:
        host: recommendations
  - name: other-paths
    route:
    - destination:
        host: recommendations
```

* **`hosts`** says which calls the rules are for: the ones to our `Service`, `recommendations`.
* **`to-hostname`** matches the path `/recommendations`, and rewrites it.
* **`other-paths`** has no `match`, so it takes everything else.

The names of the two rules are optional. We add them because Envoy writes them in its log.

## How it works

This diagram shows the call to `/recommendations` in [Run it](#run-it), with everything in place: both pods have a sidecar, and the route is there. The numbers are ports.

```mermaid
sequenceDiagram
    box shop pod
        participant S as shop
        participant R1 as network rules
        participant P1 as sidecar
    end
    box recommendations pod
        participant R2 as network rules
        participant P2 as sidecar
        participant A as recommendations
    end
    S->>R1: GET /recommendations, to the Service, port 80
    R1->>P1: sent to 15001 instead
    Note over P1: listener: port 80<br/>route: /recommendations becomes /hostname<br/>cluster: recommendations<br/>endpoint: one of the two pods
    P1->>R1: GET /hostname, to that pod, port 8080
    Note over R1: comes from the sidecar:<br/>let it through
    R1->>R2: encrypted (mutual TLS)
    R2->>P2: sent to 15006 instead
    P2->>A: GET /hostname, port 8080
    A-->>S: 200, back through both sidecars
```

The sidecar's own call leaves the pod through the same network rules. If they caught that one too, it would go round in circles. That is why the sidecar runs as a user of its own, with the number 1337, and one of the rules lets everything from that user through.

## Run it

Run the commands in the folder of this example. If you are still in the folder of another example, go there with:

```bash
cd ../istio-sidecar-traffic-interception
```

### Without the mesh

Create a namespace for this example. It keeps our applications apart from everything else on the cluster:

```bash
kubectl create namespace web-shop
```

Deploy both applications in it. The `-n` option is short for `--namespace`, and says which namespace a command is for:

```bash
kubectl apply -n web-shop -f recommendations.yaml -f shop.yaml
```

Then look at the pods. If they aren't `Running` yet, wait a few seconds and try again:

```bash
kubectl get pod -n web-shop
```

You should see three pods, with one container each:

```text
NAME                               READY   STATUS    RESTARTS   AGE
recommendations-6495bd48d9-74wf6   1/1     Running   0          11s
recommendations-6495bd48d9-c5q4q   1/1     Running   0          11s
shop-6cdb6fff7f-6lcwh              1/1     Running   0          11s
```

Make the first call, from the shop to its recommendations. With `kubectl exec` we run a command inside a pod: here, the `curl` command in the pod of the shop. The `-w` option makes `curl` also print the address it connected to:

```bash
kubectl exec -n web-shop deploy/shop -- curl -s -w "connected to %{remote_ip}:%{remote_port}\n" http://recommendations/hostname
```

One of the two `recommendations` pods should answer with its name:

```text
{
  "hostname": "recommendations-6495bd48d9-c5q4q"
}
connected to 10.96.242.246:80
```

The address is the one of the `Service`. Compare it with the `CLUSTER-IP` here:

```bash
kubectl get service -n web-shop
```

The two should be the same:

```text
NAME              TYPE        CLUSTER-IP      EXTERNAL-IP   PORT(S)   AGE
recommendations   ClusterIP   10.96.242.246   <none>        80/TCP    34s
```

Now look at the network rules in the pod. Our `curl` image doesn't have the tool for that, so we add a [temporary container](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/#ephemeral-container) to the running pod with `kubectl debug`. It shares the network of the pod, so it sees the same rules:

```bash
kubectl debug -n web-shop $(kubectl get pod -n web-shop -l app=shop -o name) --image=docker.io/istio/proxyv2:1.32.2 --profile=netadmin -c rules -- iptables-save -t nat
```

* **The part in `$( )`** looks up the name of the pod, because `kubectl debug` can't find it through the `Deployment`.
* **`--image`** is Istio's own proxy image, only because it has `iptables` in it.
* **`--profile=netadmin`** gives the container permission to read the network rules.
* **`-c rules`** is the name of the temporary container.
* **`iptables-save -t nat`** prints the rules that can change the destination of a call.

This starts the container, and shows nothing yet. What it printed is in its log:

```bash
kubectl logs -n web-shop deploy/shop -c rules
```

If it says that the container is "waiting to start", the image is still downloading, which can take a minute the first time. Try again after that. There should be no rules at all, only four empty lists:

```text
# Generated by iptables-save v1.8.10 (nf_tables) on Tue Dec 29 14:01:07 2026
*nat
:PREROUTING ACCEPT [0:0]
:INPUT ACCEPT [0:0]
:OUTPUT ACCEPT [0:0]
:POSTROUTING ACCEPT [0:0]
COMMIT
# Completed on Tue Dec 29 14:01:07 2026
```

### With the mesh

A label on the namespace tells Istio to add a sidecar to its new pods:

```bash
kubectl label namespace web-shop istio-injection=enabled
```

The pods that are already running don't change. So restart both applications, and Kubernetes replaces their pods:

```bash
kubectl rollout restart -n web-shop deployment/recommendations deployment/shop
```

Look at the pods again:

```bash
kubectl get pod -n web-shop
```

All pods should now show `2/2`, the application and its sidecar. The old ones can stay in the list for up to half a minute:

```text
NAME                               READY   STATUS    RESTARTS   AGE
recommendations-7479b5fb8c-9s8c5   2/2     Running   0          8s
recommendations-7479b5fb8c-qxbcn   2/2     Running   0          11s
shop-65954fd57-ps87k               2/2     Running   0          11s
```

Make the same call again:

```bash
kubectl exec -n web-shop deploy/shop -- curl -s -w "connected to %{remote_ip}:%{remote_port}\n" http://recommendations/hostname
```

For the shop, nothing should have changed. It still believes that it's connected to the `Service`:

```text
{
  "hostname": "recommendations-7479b5fb8c-qxbcn"
}
connected to 10.96.242.246:80
```

### The rules that catch the call

Print the network rules once more. The pod is a new one, so it needs a temporary container again:

```bash
kubectl debug -n web-shop $(kubectl get pod -n web-shop -l app=shop -o name) --image=docker.io/istio/proxyv2:1.32.2 --profile=netadmin -c rules -- iptables-save -t nat
```

Then read its log:

```bash
kubectl logs -n web-shop deploy/shop -c rules
```

This time there should be a lot of them. These are the ones that matter here:

```text
-A PREROUTING -p tcp -j ISTIO_INBOUND
-A OUTPUT -j ISTIO_OUTPUT
-A ISTIO_INBOUND -p tcp -j ISTIO_IN_REDIRECT
-A ISTIO_IN_REDIRECT -p tcp -j REDIRECT --to-ports 15006
-A ISTIO_OUTPUT -m owner --uid-owner 1337 -j RETURN
-A ISTIO_OUTPUT -j ISTIO_REDIRECT
-A ISTIO_REDIRECT -p tcp -j REDIRECT --to-ports 15001
```

Each line that starts with `-A` is a rule, and `-j` says where to go next: to another list of rules, or to a port. So read them as a path:

* **A call out** starts at `OUTPUT`, goes to `ISTIO_OUTPUT`, on to `ISTIO_REDIRECT`, and ends at port **15001**.
* **A call in** starts at `PREROUTING`, goes to `ISTIO_INBOUND`, on to `ISTIO_IN_REDIRECT`, and ends at port **15006**.
* **A call from the sidecar itself** matches `--uid-owner 1337`. `RETURN` means: stop here, and change nothing.

> [!NOTE]
> On our cluster, `istio-cni-node` writes these rules. An Istio without it adds a container called `istio-init` to every pod, which [does the same](https://istio.io/latest/docs/setup/additional-setup/cni/#using-the-init-container-without-the-istio-cni-node-agent) before the application starts.

### Listener: where the call comes in

The rules sent the call to port 15001. From here on, we ask the sidecar of the shop, with [`istioctl proxy-config`](https://istio.io/latest/docs/reference/commands/istioctl/#istioctl-proxy-config). First, its listener on that port:

```bash
istioctl proxy-config listeners deploy/shop -n web-shop --port 15001
```

The output should look like this:

```text
ADDRESSES PORT  MATCH         DESTINATION
0.0.0.0   15001 ALL           PassthroughCluster
0.0.0.0   15001 Addr: *:15001 Non-HTTP/Non-TCP
```

This listener doesn't handle the call itself. Its full configuration, which you get with `-o json`, has the setting [`useOriginalDst`](https://www.envoyproxy.io/docs/envoy/latest/api-v3/config/listener/v3/listener.proto#envoy-v3-api-field-config-listener-v3-listener-use-original-dst). It makes Envoy ask Linux where the call was going before the rules changed it, and hand the call to the listener for that address. Only when there is none, the first line applies: `PassthroughCluster` sends the call on to where it was going. The second line only stops calls to port 15001 itself.

Ours was going to port 80 of the `Service`, so look at the listener for that port:

```bash
istioctl proxy-config listeners deploy/shop -n web-shop --port 80
```

There should be one, for all addresses (`0.0.0.0`), with two lines:

```text
ADDRESSES PORT MATCH                                DESTINATION
0.0.0.0   80   Trans: raw_buffer; App: http/1.1,h2c Route: 80
0.0.0.0   80   ALL                                  PassthroughCluster
```

The first line is for plain HTTP, and that is what `curl` speaks. Its destination is `Route: 80`, so the next step is the route with the name `80`. The second line is for everything else on this port, which goes on to where it was going.

### Route: which rule matches

Ask for that route:

```bash
istioctl proxy-config routes deploy/shop -n web-shop --name 80
```

There should be one line, for our `Service`:

```text
NAME     VHOST NAME                                        DOMAINS                                                                      MATCH     VIRTUAL SERVICE
80       recommendations.web-shop.svc.cluster.local:80     recommendations.web-shop.svc.cluster.local., recommendations + 2 more...     /*        
```

* **`DOMAINS`** are the host names that this route is for. The shop called `recommendations`, and that is one of them.
* **`MATCH`** is the path. `/*` means every path, so all calls go the same way.
* **`VIRTUAL SERVICE`** is empty, because we didn't add one yet.

Nobody wrote this route: istiod made it from the `Service`. To see it change, first call the path that go-httpbin doesn't have. The `-i` option also shows the status of the response:

```bash
kubectl exec -n web-shop deploy/shop -- curl -s -i http://recommendations/recommendations
```

It should fail with a 404:

```text
HTTP/1.1 404 Not Found
access-control-allow-credentials: true
access-control-allow-origin: *
content-type: text/plain; charset=utf-8
x-content-type-options: nosniff
date: Tue, 29 Dec 2026 14:03:09 GMT
content-length: 19
x-envoy-upstream-service-time: 4
server: envoy

404 page not found
```

Now add the `VirtualService`, which rewrites that path:

```bash
kubectl apply -n web-shop -f recommendations-virtual-service.yaml
```

Make the same call again:

```bash
kubectl exec -n web-shop deploy/shop -- curl -s http://recommendations/recommendations
```

This time, you should get the name of a pod:

```text
{
  "hostname": "recommendations-7479b5fb8c-qxbcn"
}
```

Then look at the route again:

```bash
istioctl proxy-config routes deploy/shop -n web-shop --name 80
```

It should have two lines now, one for each rule in our file:

```text
NAME     VHOST NAME                                        DOMAINS                                                                      MATCH                VIRTUAL SERVICE
80       recommendations.web-shop.svc.cluster.local:80     recommendations.web-shop.svc.cluster.local., recommendations + 2 more...     /recommendations     recommendations.web-shop
80       recommendations.web-shop.svc.cluster.local:80     recommendations.web-shop.svc.cluster.local., recommendations + 2 more...     /*                   recommendations.web-shop
```

Envoy tries them from top to bottom, and takes the first one that matches. The last column says which `VirtualService` a rule comes from: the one called `recommendations`, in the namespace `web-shop`. This is how you check that a `VirtualService` arrived at the sidecar, and isn't only stored in Kubernetes.

### Cluster: which service

Both rules send the call to the same place: the host `recommendations`. For Envoy, that is a cluster. Look it up by the full name of the `Service`:

```bash
istioctl proxy-config clusters deploy/shop -n web-shop --fqdn recommendations.web-shop.svc.cluster.local
```

There should be one:

```text
SERVICE FQDN                                   PORT     SUBSET     DIRECTION     TYPE     DESTINATION RULE
recommendations.web-shop.svc.cluster.local     80       -          outbound      EDS      
```

`outbound` means that it's for calls out of this pod. The type, `EDS`, stands for Endpoint Discovery Service: the cluster doesn't hold the addresses itself, but gets them from istiod, which keeps them up to date.

Envoy puts these columns together in one name, separated by `|`: direction, port, subset and host. Our cluster has no subset, so that part is empty: `outbound|80||recommendations.web-shop.svc.cluster.local`.

### Endpoint: which pod

With that name, ask for the addresses in the cluster. Keep the quotes, because `|` means something else to your terminal:

```bash
istioctl proxy-config endpoints deploy/shop -n web-shop --cluster "outbound|80||recommendations.web-shop.svc.cluster.local"
```

There should be two:

```text
ENDPOINT             STATUS      OUTLIER CHECK     CLUSTER
10.244.1.16:8080     HEALTHY     OK                outbound|80||recommendations.web-shop.svc.cluster.local
10.244.2.23:8080     HEALTHY     OK                outbound|80||recommendations.web-shop.svc.cluster.local
```

Each line is a pod: its IP address, and port 8080, the `targetPort`. Kubernetes keeps [the same list](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/) for every `Service`, so you can compare the two:

```bash
kubectl get endpointslice -n web-shop
```

The addresses should be the same:

```text
NAME                    ADDRESSTYPE   PORTS   ENDPOINTS                 AGE
recommendations-qxrxf   IPv4          8080    10.244.2.23,10.244.1.16   3m54s
```

Envoy picks one of them for each call. So the call goes **straight to a pod**: the sidecar doesn't use the address of the `Service` anymore.

### The other side

The call now arrives at one of the `recommendations` pods. The same rules are there, and this time the one for calls in applies: it goes to port 15006. Look at that listener, in the sidecar of `recommendations`:

```bash
istioctl proxy-config listeners deploy/recommendations -n web-shop --port 15006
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

* **`Trans: tls`** takes our call, as the sidecar of the shop encrypted it.
* **`Trans: raw_buffer`** is for calls that aren't encrypted, for example from a pod without a sidecar.

Both go to the cluster `inbound|8080||`: the application in this pod. There is nothing left to choose, so that is where the call ends.

### Find a broken call

Now we use the same steps to find a problem. Stop all `recommendations` pods:

```bash
kubectl scale -n web-shop deployment/recommendations --replicas=0
```

Check that only the shop is left:

```bash
kubectl get pod -n web-shop
```

If you still see others, wait a few seconds and try again:

```text
NAME                   READY   STATUS    RESTARTS   AGE
shop-65954fd57-ps87k   2/2     Running   0          3m10s
```

Then make the call:

```bash
kubectl exec -n web-shop deploy/shop -- curl -s -i http://recommendations/recommendations
```

It should fail with a 503:

```text
HTTP/1.1 503 Service Unavailable
content-length: 19
content-type: text/plain
date: Tue, 29 Dec 2026 14:05:01 GMT
server: envoy

no healthy upstream
```

There is no application left that could send this answer. It comes from the sidecar of the shop itself: `no healthy upstream` means that it has nowhere to send the call. To see why, follow the call again. The listener for port 80 is still there:

```bash
istioctl proxy-config listeners deploy/shop -n web-shop --port 80
```

It should be the same as before:

```text
ADDRESSES PORT MATCH                                DESTINATION
0.0.0.0   80   Trans: raw_buffer; App: http/1.1,h2c Route: 80
0.0.0.0   80   ALL                                  PassthroughCluster
```

So is the route:

```bash
istioctl proxy-config routes deploy/shop -n web-shop --name 80
```

It should still have both rules:

```text
NAME     VHOST NAME                                        DOMAINS                                                                      MATCH                VIRTUAL SERVICE
80       recommendations.web-shop.svc.cluster.local:80     recommendations.web-shop.svc.cluster.local., recommendations + 2 more...     /recommendations     recommendations.web-shop
80       recommendations.web-shop.svc.cluster.local:80     recommendations.web-shop.svc.cluster.local., recommendations + 2 more...     /*                   recommendations.web-shop
```

And the cluster, as the `Service` still exists:

```bash
istioctl proxy-config clusters deploy/shop -n web-shop --fqdn recommendations.web-shop.svc.cluster.local
```

Nothing should have changed here either:

```text
SERVICE FQDN                                   PORT     SUBSET     DIRECTION     TYPE     DESTINATION RULE
recommendations.web-shop.svc.cluster.local     80       -          outbound      EDS      
```

That leaves the endpoints:

```bash
istioctl proxy-config endpoints deploy/shop -n web-shop --cluster "outbound|80||recommendations.web-shop.svc.cluster.local"
```

This should be an empty list, and that is the problem:

```text
ENDPOINT     STATUS     OUTLIER CHECK     CLUSTER
```

The log of the sidecar tells the same story in one line:

```bash
kubectl logs -n web-shop deploy/shop -c istio-proxy --tail=1
```

It should be about our last call. If it isn't, wait a few seconds and try again:

```text
[2026-12-29T14:05:01.534Z] "GET /recommendations HTTP/1.1" 503 UH no_healthy_upstream - "-" 0 19 0 - "-" "curl/8.16.0" "76f29067-b33d-40e2-8cd9-cce7ab670c9e" "recommendations" "-" outbound|80||recommendations.web-shop.svc.cluster.local - 10.96.242.246:80 10.244.2.24:49920 - to-hostname
```

You can find every step in it:

| In the log | Step |
| --- | --- |
| `10.96.242.246:80` | where the shop was going: the `Service` |
| `to-hostname` | the route: our first rule |
| `outbound\|80\|\|recommendations.web-shop.svc.cluster.local` | the cluster |
| `"-"`, right before the cluster | the endpoint: none |
| `503 UH` | the result. [`UH`](https://www.envoyproxy.io/docs/envoy/latest/configuration/advanced/substitution_formatter#config-access-log-format-response-flags) stands for "no healthy upstream" |

So the log says at which step a call stopped, and `istioctl proxy-config` shows what the sidecar knows about that step. Start the pods again:

```bash
kubectl scale -n web-shop deployment/recommendations --replicas=2
```

Wait until they are ready:

```bash
kubectl rollout status -n web-shop deployment/recommendations
```

It should end with this line:

```text
deployment "recommendations" successfully rolled out
```

Then make the call one last time:

```bash
kubectl exec -n web-shop deploy/shop -- curl -s http://recommendations/recommendations
```

It should work again, with the name of a new pod:

```text
{
  "hostname": "recommendations-7479b5fb8c-z5xpd"
}
```

### Clean up

Delete the namespace, with everything in it, and keep the cluster with Istio:

```bash
kubectl delete namespace web-shop
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how network rules hand a call to the sidecar, and how to follow it from there with `istioctl proxy-config`: the listener where it comes in, the route that matches, the cluster it goes to, and the endpoint that answers. When a call fails, the same four commands show you at which step it stops. In [ambient mode](../istio-ambient-hello-world/README.md) there is no sidecar, and the ztunnel that replaces it has a command of its own, [`istioctl ztunnel-config`](https://istio.io/latest/docs/reference/commands/istioctl/#istioctl-ztunnel-config).

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
