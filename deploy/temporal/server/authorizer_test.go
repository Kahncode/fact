package main

import (
	"context"
	"testing"

	taskqueuepb "go.temporal.io/api/taskqueue/v1"
	"go.temporal.io/api/workflowservice/v1"
	"go.temporal.io/server/common/authorization"
)

// call is one call of a JWT whose `<held>:<role>` permission is its only one, on namespace `on`.
type call struct {
	held, on         string
	role             authorization.Role
	api              string
	request          any
	projectWorkflows bool
}

func (c call) decide(t *testing.T) authorization.Decision {
	t.Helper()
	claims := &authorization.Claims{Namespaces: map[string]authorization.Role{c.held: c.role}}
	target := &authorization.CallTarget{APIName: workflowService + c.api, Namespace: c.on, Request: c.request}
	result, err := newFactAuthorizer(c.projectWorkflows).Authorize(context.Background(), claims, target)
	if err != nil {
		t.Fatal(err)
	}
	return result.Decision
}

func decide(t *testing.T, role authorization.Role, api string, request any) authorization.Decision {
	t.Helper()
	return call{held: "default", on: "default", role: role, api: api, request: request}.decide(t)
}

func pollIn(namespace, queue string) *workflowservice.PollActivityTaskQueueRequest {
	return &workflowservice.PollActivityTaskQueueRequest{Namespace: namespace, TaskQueue: &taskqueuepb.TaskQueue{Name: queue}}
}

func poll(queue string) *workflowservice.PollActivityTaskQueueRequest {
	return pollIn("default", queue)
}

func TestWorkerPollsAndCompletesRunnerActivities(t *testing.T) {
	for _, call := range []struct {
		api     string
		request any
	}{
		{"PollActivityTaskQueue", poll("runner-docker")},
		{"PollActivityTaskQueue", poll("runner-docker-pc1")},
		{"PollActivityTaskQueue", poll("past-cap-docker")},
		{"RespondActivityTaskCompleted", &workflowservice.RespondActivityTaskCompletedRequest{}},
		{"RecordActivityTaskHeartbeat", &workflowservice.RecordActivityTaskHeartbeatRequest{}},
		{"DescribeNamespace", &workflowservice.DescribeNamespaceRequest{}},
	} {
		if got := decide(t, authorization.RoleWorker, call.api, call.request); got != authorization.DecisionAllow {
			t.Errorf("worker %s: got %v, want allow", call.api, got)
		}
	}
}

func TestWorkerIsRefusedEverythingElse(t *testing.T) {
	for _, call := range []struct {
		api     string
		request any
	}{
		{"PollActivityTaskQueue", poll("control")},
		{"PollWorkflowTaskQueue", &workflowservice.PollWorkflowTaskQueueRequest{}},
		{"StartWorkflowExecution", &workflowservice.StartWorkflowExecutionRequest{}},
		{"SignalWorkflowExecution", &workflowservice.SignalWorkflowExecutionRequest{}},
		{"TerminateWorkflowExecution", &workflowservice.TerminateWorkflowExecutionRequest{}},
		{"RespondActivityTaskCompletedById", &workflowservice.RespondActivityTaskCompletedByIdRequest{}},
	} {
		if got := decide(t, authorization.RoleWorker, call.api, call.request); got != authorization.DecisionDeny {
			t.Errorf("worker %s: got %v, want deny", call.api, got)
		}
	}
}

func TestOtherRolesKeepTheDefaultAuthorizer(t *testing.T) {
	if got := decide(t, authorization.RoleWriter, "PollActivityTaskQueue", poll("control")); got != authorization.DecisionAllow {
		t.Errorf("writer poll: got %v, want allow", got)
	}
	if got := decide(t, authorization.RoleReader, "StartWorkflowExecution", nil); got != authorization.DecisionDeny {
		t.Errorf("reader start: got %v, want deny", got)
	}
	if got := decide(t, authorization.RoleWorker|authorization.RoleWriter, "StartWorkflowExecution", nil); got != authorization.DecisionAllow {
		t.Errorf("worker+writer start: got %v, want allow", got)
	}
}

func TestWorkerJwtOfOneNamespaceIsRefusedOnAnother(t *testing.T) {
	for _, on := range []string{"fact-beta", "default"} {
		for _, c := range []call{
			{api: "PollActivityTaskQueue", request: pollIn(on, "runner-beta.docker")},
			{api: "RespondActivityTaskCompleted", request: &workflowservice.RespondActivityTaskCompletedRequest{}},
			{api: "PollWorkflowTaskQueue", request: &workflowservice.PollWorkflowTaskQueueRequest{}, projectWorkflows: true},
		} {
			c.held, c.on, c.role = "fact-alpha", on, authorization.RoleWorker
			if got := c.decide(t); got != authorization.DecisionDeny {
				t.Errorf("fact-alpha:worker %s on %s: got %v, want deny", c.api, on, got)
			}
		}
	}
	own := call{held: "fact-alpha", on: "fact-alpha", role: authorization.RoleWorker,
		api: "PollActivityTaskQueue", request: pollIn("fact-alpha", "runner-alpha.docker")}
	if got := own.decide(t); got != authorization.DecisionAllow {
		t.Errorf("fact-alpha:worker poll on fact-alpha: got %v, want allow", got)
	}
}

func workflowTaskCalls(namespace string) []call {
	return []call{
		{api: "PollWorkflowTaskQueue", request: &workflowservice.PollWorkflowTaskQueueRequest{}},
		{api: "RespondWorkflowTaskCompleted", request: &workflowservice.RespondWorkflowTaskCompletedRequest{}},
		{api: "RespondQueryTaskCompleted", request: &workflowservice.RespondQueryTaskCompletedRequest{}},
		{api: "DescribeWorkflowExecution", request: &workflowservice.DescribeWorkflowExecutionRequest{}},
		{api: "PollActivityTaskQueue", request: pollIn(namespace, ControlQueue)},
		{api: "SetWorkerDeploymentCurrentVersion", request: &workflowservice.SetWorkerDeploymentCurrentVersionRequest{}},
		{api: "DescribeWorkerDeploymentVersion", request: &workflowservice.DescribeWorkerDeploymentVersionRequest{}},
	}
}

func TestProjectWorkflowsLetAWorkerRunItsOwnNamespacesWorkflowTasks(t *testing.T) {
	for _, c := range workflowTaskCalls("fact-alpha") {
		c.held, c.on, c.role, c.projectWorkflows = "fact-alpha", "fact-alpha", authorization.RoleWorker, true
		if got := c.decide(t); got != authorization.DecisionAllow {
			t.Errorf("project workflows on, fact-alpha:worker %s: got %v, want allow", c.api, got)
		}
	}
	never := []call{
		{api: "StartWorkflowExecution", request: &workflowservice.StartWorkflowExecutionRequest{}},
		{api: "SignalWorkflowExecution", request: &workflowservice.SignalWorkflowExecutionRequest{}},
		{api: "PollActivityTaskQueue", request: pollIn("fact-alpha", "factory")},
	}
	for _, c := range never {
		c.held, c.on, c.role, c.projectWorkflows = "fact-alpha", "fact-alpha", authorization.RoleWorker, true
		if got := c.decide(t); got != authorization.DecisionDeny {
			t.Errorf("project workflows on, fact-alpha:worker %s: got %v, want deny", c.api, got)
		}
	}
}

func TestWorkflowTasksStayTheControlWorkersWithoutTheSettingOrOutsideAProjectNamespace(t *testing.T) {
	for _, setting := range []struct {
		namespace        string
		projectWorkflows bool
	}{{"fact-alpha", false}, {"default", true}} {
		for _, c := range workflowTaskCalls(setting.namespace) {
			c.held, c.on, c.role = setting.namespace, setting.namespace, authorization.RoleWorker
			c.projectWorkflows = setting.projectWorkflows
			if got := c.decide(t); got != authorization.DecisionDeny {
				t.Errorf("%s:worker %s (project workflows %v): got %v, want deny",
					setting.namespace, c.api, setting.projectWorkflows, got)
			}
		}
	}
}
