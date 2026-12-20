import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { projectsQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { allowed, useReadOnly } from "@/lib/access";
import { NEW_CHAT } from "@/lib/chats";
import { FACTORY_PROJECT } from "@/lib/factory";
import { useShortcuts } from "@/lib/shortcuts";

// New chat (docs/spec/ui-chats.md, Chats): it opens an empty chat in the project, where the first message
// creates the session (nothing exists before it, as New task). On Home it first asks which project, among the active
// ones the person may write. `c` opens it, as the button does.

function useOpenNew() {
  const navigate = useNavigate();
  return (project: string) =>
    void navigate({ to: "/projects/$project/chats/$key", params: { project, key: NEW_CHAT } });
}

/** A project's New chat: the empty chat at once. */
export function NewChatButton({ project }: { project: string }) {
  const open = useOpenNew();
  const readOnly = useReadOnly();
  useShortcuts(
    "Chats",
    [
      {
        keys: ["c"],
        label: "New chat",
        run: () => {
          open(project);
        },
      },
    ],
    !readOnly,
  );
  return (
    <Button
      writes
      size="sm"
      variant="secondary"
      onClick={() => {
        open(project);
      }}
    >
      <Icon name="ai" />
      New chat
    </Button>
  );
}

/** Home's New chat: which project first, then its empty chat. */
export function NewChatPicker() {
  const open = useOpenNew();
  const projects = useQuery(projectsQuery);
  const [picking, setPicking] = useState(false);
  useShortcuts("Chats", [
    {
      keys: ["c"],
      label: "New chat",
      run: () => {
        setPicking(true);
      },
    },
  ]);
  const writable = (projects.data ?? []).filter(
    (project) =>
      project.status === "active" &&
      allowed({ access: project.access, signedIn: true }).write &&
      project.name !== FACTORY_PROJECT,
  );
  return (
    <Popover
      open={picking}
      onClose={() => {
        setPicking(false);
      }}
      align="end"
      className="w-64 p-1"
      trigger={
        <Button
          size="sm"
          variant="secondary"
          aria-expanded={picking}
          aria-haspopup="menu"
          onClick={() => {
            setPicking(!picking);
          }}
        >
          <Icon name="ai" />
          New chat
        </Button>
      }
    >
      <p className="px-2 pt-1 pb-1.5 text-xs text-ink-muted">Which project?</p>
      <Menu label="Which project?">
        {writable.length === 0 && (
          <p className="px-2 py-1.5 text-sm text-ink-muted">No project you may write.</p>
        )}
        {writable.map((project) => (
          <MenuItem
            key={project.id}
            onClick={() => {
              setPicking(false);
              open(project.name);
            }}
          >
            {project.name}
          </MenuItem>
        ))}
      </Menu>
    </Popover>
  );
}
