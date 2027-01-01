# Istio Service Mesh Tutorials

[![MIT licensed](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)

_These tutorials are also on [codenotfound.com](https://codenotfound.com/topics/service-mesh-istio/)._

Hands-on tutorials that get you up and running with [Istio](https://istio.io/), on a local cluster.

The explanation of every tutorial lives in the `README.md` of its folder, right next to the YAML files it describes. All commands and their output come from a real cluster, with **Istio 1.32** and **Kubernetes 1.36**.

## What is Istio?

[Istio](https://istio.io/latest/docs/overview/what-is-istio/) is an open source **service mesh**: a layer that you add on top of your existing applications, to secure, route and monitor the calls between them. You need few or no changes in the applications themselves. Istio runs on [Kubernetes](https://kubernetes.io/).

Istio sends the calls through proxies, and has [two modes](https://istio.io/latest/docs/overview/dataplane-modes/) that differ in where those proxies run. In **sidecar mode**, every pod gets a proxy of its own. In **ambient mode**, the pods stay as they are: all pods on a node share one proxy, and you add a second one only where you need to work with HTTP.

## Tutorials

The tutorials are ordered as a learning path. If you are new to Istio, start at the top.

_Would you like to see another tutorial? [Open an issue](https://github.com/code-not-found/service-mesh-istio/issues)._

### Setup

Most tutorials use the cluster of this first one. A tutorial that needs a different configuration says so.

| Tutorial | What you will learn |
| --- | --- |
| [Istio Local Setup Example](istio-local-setup/README.md) | Create a Kubernetes cluster of three nodes with `kind`, and install Istio on it for both sidecar and ambient mode |

### Hello World

Both tutorials use the same two applications, so you can compare the two modes. Do the sidecar one first if you are new to service meshes: it explains the basics.

| Tutorial | What you will learn |
| --- | --- |
| [Istio Sidecar Hello World Example](istio-sidecar-hello-world/README.md) | Add two applications to the mesh with a sidecar, follow a call in the logs, and route it with a `VirtualService` |
| [Istio Ambient Hello World Example](istio-ambient-hello-world/README.md) | Do the same without sidecars: encrypt the calls with ztunnel, add a waypoint, and route a call with an `HTTPRoute` |

### Traffic

What happens to a call between two applications in the mesh, and how to look at it.

| Tutorial | What you will learn |
| --- | --- |
| [Istio Sidecar Traffic Flow Example](istio-sidecar-traffic-flow/README.md) | See the network rules that send a call to the sidecar, and follow it with `istioctl proxy-config` through listeners, routes, clusters and endpoints |
| [Istio Ambient Traffic Flow Example](istio-ambient-traffic-flow/README.md) | Follow the same call without sidecars: see the network rules that send it to ztunnel, where ztunnel sends it with `istioctl ztunnel-config`, and what a waypoint adds |

### Observability

What the proxies can tell you about the calls between your applications, in both modes.

| Tutorial | What you will learn |
| --- | --- |
| [Istio Metrics Prometheus Example](istio-metrics/README.md) | Collect the metrics of the proxies with Prometheus, show them in Grafana, and see how many calls there are, how many go wrong, and how long they take |
| [Istio Tracing Jaeger Example](istio-tracing/README.md) | Follow one call through three applications in Jaeger, and repair a trace that breaks because an application doesn't pass on the headers |
| [Istio Access Logs Example](istio-access-logs/README.md) | Look up what happened to a call in the log of a sidecar, ztunnel and a waypoint, choose what gets logged, and set the log levels of the proxies |

## Requirements

* Windows, macOS or Linux, with at least 8 GB of memory.
* Docker Desktop, kind, kubectl and istioctl. The [local setup](istio-local-setup/README.md#install-the-tools) shows how to check and install each of them.

## References

* [Istio - Project](https://istio.io/)
* [Istio - Documentation](https://istio.io/latest/docs/)
* [Kubernetes Gateway API](https://gateway-api.sigs.k8s.io/)
* [GitHub - istio/istio](https://github.com/istio/istio)
* [Stack Overflow - Istio Questions](https://stackoverflow.com/questions/tagged/istio)
