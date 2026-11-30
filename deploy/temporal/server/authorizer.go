package main

import (
	"context"
	"strings"

	"go.temporal.io/api/workflowservice/v1"
	"go.temporal.io/server/common/authorization"
)

// workflowService prefixes every WorkflowService API name the authorizer sees.
const workflowService = "/temporal.api.workflowservice.v1.WorkflowService/"

// RunnerQueuePrefix is the only task queue prefix a worker JWT may poll: a runner's `runner-<pool>` and its machine
// queues `runner-<pool>-<machine id>` (`docs/spec/19-cloud.md`, Control and runners).
const RunnerQueuePrefix = "runner-"

// workerAPIs are the calls an activity worker makes: validate its namespace, poll, heartbeat, complete (by task token
// only, never by workflow and activity id) and say it is shutting down. Workflow tasks are not in it: they belong to the
// control worker, and a workflow task's commands can start, signal or cancel other workflows.
var workerAPIs = map[string]bool{
	"DescribeNamespace":            true,
	"PollActivityTaskQueue":        true,
	"RecordActivityTaskHeartbeat":  true,
	"RespondActivityTaskCompleted": true,
	"RespondActivityTaskFailed":    true,
	"RespondActivityTaskCanceled":  true,
	"RecordWorkerHeartbeat":        true,
	"ShutdownWorker":               true,
}

// factAuthorizer is Temporal's default authorizer plus a meaning for the `worker` role. The default one compares roles
// as numbers, so `<namespace>:worker` (the lowest bit) is allowed nothing beyond health checks, and polling is a write
// like starting or terminating a workflow: no config gives "poll and complete, never start, signal or terminate".
type factAuthorizer struct {
	base authorization.Authorizer
}

func newFactAuthorizer() authorization.Authorizer {
	return &factAuthorizer{base: authorization.NewDefaultAuthorizer()}
}

func (a *factAuthorizer) Authorize(
	ctx context.Context, claims *authorization.Claims, target *authorization.CallTarget,
) (authorization.Result, error) {
	if claims != nil && claims.Namespaces[target.Namespace]&authorization.RoleWorker != 0 && workerMayCall(target) {
		return authorization.Result{Decision: authorization.DecisionAllow}, nil
	}
	return a.base.Authorize(ctx, claims, target)
}

func workerMayCall(target *authorization.CallTarget) bool {
	api, ok := strings.CutPrefix(target.APIName, workflowService)
	if !ok || !workerAPIs[api] {
		return false
	}
	if poll, isPoll := target.Request.(*workflowservice.PollActivityTaskQueueRequest); isPoll {
		return strings.HasPrefix(poll.GetTaskQueue().GetName(), RunnerQueuePrefix)
	}
	return api != "PollActivityTaskQueue"
}
