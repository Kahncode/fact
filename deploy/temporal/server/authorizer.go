package main

import (
	"context"
	"strings"

	"go.temporal.io/api/workflowservice/v1"
	"go.temporal.io/server/common/authorization"
)

// workflowService prefixes every WorkflowService API name the authorizer sees.
const workflowService = "/temporal.api.workflowservice.v1.WorkflowService/"

// RunnerQueuePrefix starts a runner's queues: its pool's `runner-<pool>` and its machine's `runner-<pool>-<machine id>`
// (`docs/spec/project-isolation.md`, Control and runners).
const RunnerQueuePrefix = "runner-"

// PastCapQueuePrefix starts the queue a pool's light workspaces are prepared on, past its cap: `past-cap-<pool>`
// (`fact.core.activity_contract.PAST_CAP_QUEUE_PREFIX`), which every runner of the pool polls too.
const PastCapQueuePrefix = "past-cap-"

// ProjectNamespacePrefix starts the name of each project's namespace, `fact-<project>`
// (`fact.core.temporal_namespaces`): a namespace holding one project's work alone. The server's `default`
// does not start with it.
const ProjectNamespacePrefix = "fact-"

// ControlQueue is the queue of a project's control activities (`fact.core.activity_contract.CONTROL_QUEUE`).
const ControlQueue = "control"

// workerAPIs are the calls an activity worker makes: validate its namespace, poll, heartbeat, complete (by task token
// only, never by workflow and activity id) and say it is shutting down. Workflow tasks are not in it: a
// workflow task's commands can start, signal or cancel other workflows.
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

// workflowTaskAPIs are the calls a workflow worker makes beyond an activity worker's: poll and complete workflow tasks,
// answer queries, read a history its cache lost. It also asks whether a run it holds a slot for is closed, to free the
// slot (`fact.worker.slots`). Allowed to a worker JWT only in a project's namespace, and only with
// `projectWorkflows` on (`TEMPORAL_RUNNER_WORKFLOWS`): once a project's workflows run on its runners, every command a
// workflow task carries stays inside the project's own namespace (`docs/spec/project-isolation.md`, Project isolation).
// The runner of a project's newest generation also makes its versions current and reads their drainage
// (`fact.worker.deployments`): the worker deployment calls, which reach only that project's own namespace.
var workflowTaskAPIs = map[string]bool{
	"PollWorkflowTaskQueue":             true,
	"RespondWorkflowTaskCompleted":      true,
	"RespondWorkflowTaskFailed":         true,
	"RespondQueryTaskCompleted":         true,
	"GetWorkflowExecutionHistory":       true,
	"DescribeWorkflowExecution":         true,
	"ResetStickyTaskQueue":              true,
	"SetWorkerDeploymentCurrentVersion": true,
	"DescribeWorkerDeployment":          true,
	"DescribeWorkerDeploymentVersion":   true,
}

// factAuthorizer is Temporal's default authorizer plus a meaning for the `worker` role. The default one compares roles
// as numbers, so `<namespace>:worker` (the lowest bit) is allowed nothing beyond health checks, and polling is a write
// like starting or terminating a workflow: no config gives "poll and complete, never start, signal or terminate".
// A worker JWT's role is looked up for the call's own namespace, so it reaches no other namespace than those it names.
type factAuthorizer struct {
	base authorization.Authorizer
	// projectWorkflows lets a worker JWT of a project's namespace also run that namespace's workflow tasks and control
	// activities (`TEMPORAL_RUNNER_WORKFLOWS`, on in the hosted factory: the runners run their projects' workflows).
	projectWorkflows bool
}

func newFactAuthorizer(projectWorkflows bool) authorization.Authorizer {
	return &factAuthorizer{base: authorization.NewDefaultAuthorizer(), projectWorkflows: projectWorkflows}
}

func (a *factAuthorizer) Authorize(
	ctx context.Context, claims *authorization.Claims, target *authorization.CallTarget,
) (authorization.Result, error) {
	if claims != nil && claims.Namespaces[target.Namespace]&authorization.RoleWorker != 0 && a.workerMayCall(target) {
		return authorization.Result{Decision: authorization.DecisionAllow}, nil
	}
	return a.base.Authorize(ctx, claims, target)
}

func (a *factAuthorizer) workerMayCall(target *authorization.CallTarget) bool {
	api, ok := strings.CutPrefix(target.APIName, workflowService)
	if !ok {
		return false
	}
	project := a.projectWorkflows && strings.HasPrefix(target.Namespace, ProjectNamespacePrefix)
	if project && workflowTaskAPIs[api] {
		return true
	}
	if !workerAPIs[api] {
		return false
	}
	if poll, isPoll := target.Request.(*workflowservice.PollActivityTaskQueueRequest); isPoll {
		queue := poll.GetTaskQueue().GetName()
		return strings.HasPrefix(queue, RunnerQueuePrefix) || strings.HasPrefix(queue, PastCapQueuePrefix) ||
			(project && queue == ControlQueue)
	}
	return api != "PollActivityTaskQueue"
}
