package main

import (
	"context"
	"testing"

	taskqueuepb "go.temporal.io/api/taskqueue/v1"
	"go.temporal.io/api/workflowservice/v1"
	"go.temporal.io/server/common/authorization"
)

func decide(t *testing.T, role authorization.Role, api string, request any) authorization.Decision {
	t.Helper()
	claims := &authorization.Claims{Namespaces: map[string]authorization.Role{"default": role}}
	target := &authorization.CallTarget{APIName: workflowService + api, Namespace: "default", Request: request}
	result, err := newFactAuthorizer().Authorize(context.Background(), claims, target)
	if err != nil {
		t.Fatal(err)
	}
	return result.Decision
}

func poll(queue string) *workflowservice.PollActivityTaskQueueRequest {
	return &workflowservice.PollActivityTaskQueueRequest{Namespace: "default", TaskQueue: &taskqueuepb.TaskQueue{Name: queue}}
}

func TestWorkerPollsAndCompletesRunnerActivities(t *testing.T) {
	for _, call := range []struct {
		api     string
		request any
	}{
		{"PollActivityTaskQueue", poll("runner-docker")},
		{"PollActivityTaskQueue", poll("runner-docker-pc1")},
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
