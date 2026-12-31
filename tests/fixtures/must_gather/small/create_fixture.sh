#!/bin/bash
# Create small must-gather fixture for testing

FIXTURE_DIR="$(dirname "$0")"
cd "$FIXTURE_DIR"

echo "Creating small must-gather fixture..."

# Create directory structure
mkdir -p namespaces/test-namespace/core/pods
mkdir -p namespaces/test-namespace/core/events
mkdir -p namespaces/test-namespace/logs
mkdir -p namespaces/kube-system/core/pods
mkdir -p cluster-scoped-resources/core/nodes
mkdir -p cluster-scoped-resources/operators.coreos.com/clusteroperators

# Create 10 pod YAMLs
echo "Creating pod YAMLs..."
for i in {1..10}; do
cat > "namespaces/test-namespace/core/pods/pod-$i.yaml" <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: test-pod-$i
  namespace: test-namespace
  creationTimestamp: "2026-09-10T10:00:0${i}Z"
spec:
  containers:
  - name: main
    image: registry.redhat.io/test:latest
    imagePullPolicy: Always
status:
  phase: $([ $i -le 3 ] && echo "Failed" || echo "Running")
  conditions:
  - type: Ready
    status: $([ $i -le 3 ] && echo "\"False\"" || echo "\"True\"")
    reason: $([ $i -le 3 ] && echo "ImagePullBackOff" || echo "")
  containerStatuses:
  - name: main
    ready: $([ $i -le 3 ] && echo "false" || echo "true")
    restartCount: $([ $i -le 3 ] && echo "5" || echo "0")
    state:
      $([ $i -le 3 ] && echo "waiting:" || echo "running:")
        $([ $i -le 3 ] && echo "reason: ImagePullBackOff" || echo "startedAt: 2026-09-10T10:00:0${i}Z")
EOF
done

# Create 10 log files
echo "Creating log files..."
for i in {1..10}; do
cat > "namespaces/test-namespace/logs/test-pod-$i-main.log" <<EOF
2026-09-10T10:00:0${i}Z INFO Starting application
2026-09-10T10:00:0${i}Z ERROR Failed to pull image: authentication required
2026-09-10T10:00:0${i}Z WARN Retrying in 10s
2026-09-10T10:00:0${i}Z ERROR ImagePullBackOff: registry.redhat.io/test:latest
2026-09-10T10:00:0${i}Z INFO Back-off pulling image "registry.redhat.io/test:latest"
EOF
done

# Create 20 event files
echo "Creating event files..."
for i in {1..20}; do
cat > "namespaces/test-namespace/core/events/event-$i.yaml" <<EOF
apiVersion: v1
kind: Event
metadata:
  name: event-$i
  namespace: test-namespace
  creationTimestamp: "2026-09-10T10:00:$(printf "%02d" $i)Z"
firstTimestamp: "2026-09-10T10:00:$(printf "%02d" $i)Z"
lastTimestamp: "2026-09-10T10:00:$(printf "%02d" $i)Z"
reason: $([ $i -le 10 ] && echo "Failed" || echo "Started")
message: $([ $i -le 10 ] && echo "\"Failed to pull image registry.redhat.io/test:latest\"" || echo "\"Started container\"")
type: $([ $i -le 10 ] && echo "Warning" || echo "Normal")
involvedObject:
  kind: Pod
  name: test-pod-$(($i % 10 + 1))
  namespace: test-namespace
EOF
done

# Create 2 node YAMLs
echo "Creating node YAMLs..."
cat > "cluster-scoped-resources/core/nodes/node-1.yaml" <<EOF
apiVersion: v1
kind: Node
metadata:
  name: worker-1
  creationTimestamp: "2026-09-01T00:00:00Z"
status:
  conditions:
  - type: Ready
    status: "False"
    reason: KubeletNotReady
    message: "Container runtime not ready"
  - type: DiskPressure
    status: "True"
    reason: KubeletHasDiskPressure
EOF

cat > "cluster-scoped-resources/core/nodes/node-2.yaml" <<EOF
apiVersion: v1
kind: Node
metadata:
  name: worker-2
  creationTimestamp: "2026-09-01T00:00:00Z"
status:
  conditions:
  - type: Ready
    status: "True"
    reason: KubeletReady
EOF

# Create 3 kube-system pods
echo "Creating kube-system pods..."
for i in {1..3}; do
cat > "namespaces/kube-system/core/pods/system-pod-$i.yaml" <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: system-pod-$i
  namespace: kube-system
  creationTimestamp: "2026-09-01T00:00:00Z"
spec:
  containers:
  - name: system
    image: k8s.gcr.io/system:v1.0
status:
  phase: Running
  conditions:
  - type: Ready
    status: "True"
EOF
done

# Create operator status
echo "Creating cluster operators..."
cat > "cluster-scoped-resources/operators.coreos.com/clusteroperators/authentication.yaml" <<EOF
apiVersion: operators.coreos.com/v1
kind: ClusterOperator
metadata:
  name: authentication
status:
  conditions:
  - type: Available
    status: "True"
  - type: Degraded
    status: "False"
  - type: Progressing
    status: "False"
EOF

cat > "cluster-scoped-resources/operators.coreos.com/clusteroperators/network.yaml" <<EOF
apiVersion: operators.coreos.com/v1
kind: ClusterOperator
metadata:
  name: network
status:
  conditions:
  - type: Available
    status: "False"
    reason: Degraded
    message: "Network operator degraded due to configuration error"
  - type: Degraded
    status: "True"
  - type: Progressing
    status: "False"
EOF

FILE_COUNT=$(find . -type f | wc -l)
echo ""
echo "✅ Small must-gather fixture created successfully!"
echo "   Total files: $FILE_COUNT"
echo "   Location: $(pwd)"
