import React, { useMemo, useState } from "react";
import {
  Box,
  Button,
  Checkbox,
  CircularProgress,
  Collapse,
  Dialog,
  DialogActions,
  DialogContent,
  IconButton,
  InputAdornment,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import AssignmentOutlinedIcon from "@mui/icons-material/AssignmentOutlined";
import ExpandMoreOutlinedIcon from "@mui/icons-material/ExpandMoreOutlined";
import AssignmentTurnedInOutlinedIcon from "@mui/icons-material/AssignmentTurnedInOutlined";
import SearchOutlinedIcon from "@mui/icons-material/SearchOutlined";
import CloseOutlinedIcon from "@mui/icons-material/CloseOutlined";

import type { SubmissionProject } from "@/types/dataTypes";
import DialogHeader from "@/components/common/DialogHeader";
import {
  assignTaskContentSx,
  assignTaskLoadingSx,
  assignTaskMilestoneListSx,
  assignTaskNestedListSx,
  assignTaskSearchBarSx,
  assignTaskTaskListSx,
  assignTaskToolbarSx,
  assignTaskTreeSx,
} from "@/styles/common";
import { RotatingChevron } from "@/animations/MotionPrimitives";

/** Time Sheet Cost Category declaration used across the frontend. */
export type TimeSheetCostCategory = {
  id: number;
  name: string;
};

/** Time Sheet Phase Mapping declaration used across the frontend. */
export type TimeSheetPhaseMapping = {
  id: number;
  phase: string;
  cost_category: number | null;
  cost_category_name?: string | null;
};

/** Time Sheet Cost Master declaration used across the frontend. */
export type TimeSheetCostMaster = {
  id: number;
  name: string;
  cost_category: number | null;
};

type AssignCostMasterTasksModalProps = {
  open: boolean;
  projects: SubmissionProject[];
  phases: TimeSheetPhaseMapping[];
  costCategories: TimeSheetCostCategory[];
  costMasters: TimeSheetCostMaster[];
  loading?: boolean;
  errorMessage?: string;
  submitting?: boolean;
  onClose: () => void;
  onSubmit: (selection: Record<number, number[]>) => void | Promise<void>;
};

/** Phase → category → cost master tree, possibly narrowed by the search. */
type TaskTree = {
  name: string;
  categories: { category: TimeSheetCostCategory; masters: TimeSheetCostMaster[] }[];
}[];

const phaseOrder = ["Sales", "Execution", "Service"];

const getProjectLabel = (project: SubmissionProject) =>
  [project.code, project.description].filter(Boolean).join(" - ") ||
  `Project ${project.id}`;

const phaseIdsOf = (phase: TaskTree[number]) =>
  phase.categories.flatMap(({ masters }) => masters.map((master) => master.id));
const treeIdsOf = (tree: TaskTree) => tree.flatMap(phaseIdsOf);

/**
 * Keep what matches `query`: a matching phase or category keeps everything
 * under it; otherwise only matching cost masters stay. Empty branches drop.
 */
const filterTree = (tree: TaskTree, query: string): TaskTree => {
  const matches = (text: string | null | undefined) =>
    (text ?? "").toLowerCase().includes(query);
  return tree
    .map((phase) =>
      matches(phase.name)
        ? phase
        : {
            ...phase,
            categories: phase.categories
              .map((entry) =>
                matches(entry.category.name)
                  ? entry
                  : { ...entry, masters: entry.masters.filter((master) => matches(master.name)) },
              )
              .filter((entry) => entry.masters.length > 0),
          },
    )
    .filter((phase) => phase.categories.length > 0);
};

const AssignCostMasterTasksModal: React.FC<AssignCostMasterTasksModalProps> = ({
  open,
  projects,
  phases,
  costCategories,
  costMasters,
  loading = false,
  errorMessage,
  submitting = false,
  onClose,
  onSubmit,
}) => {
  const [expandedKeys, setExpandedKeys] = useState<string[]>([]);
  // While searching every match is open; this holds what the user folded.
  const [collapsedWhileSearching, setCollapsedWhileSearching] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [selectedByProject, setSelectedByProject] = useState<
    Record<number, number[]>
  >({});

  // Reset transient state when the dialog closes, adjusting during render
  // (previous-value pattern) instead of in an effect.
  const [wasOpen, setWasOpen] = useState<boolean>(open);
  if (wasOpen !== open) {
    setWasOpen(open);
    if (!open) {
      setExpandedKeys([]);
      setCollapsedWhileSearching([]);
      setSearch("");
      setSelectedByProject({});
    }
  }

  const categoryById = useMemo(
    () => new Map(costCategories.map((category) => [category.id, category])),
    [costCategories],
  );

  const costMastersByCategory = useMemo(() => {
    const grouped = new Map<number, TimeSheetCostMaster[]>();
    costMasters.forEach((costMaster) => {
      if (costMaster.cost_category === null) {
        return;
      }

      const current = grouped.get(costMaster.cost_category) ?? [];
      current.push(costMaster);
      grouped.set(costMaster.cost_category, current);
    });

    grouped.forEach((items) =>
      items.sort((a, b) => a.name.localeCompare(b.name)),
    );
    return grouped;
  }, [costMasters]);

  const fullTree = useMemo<TaskTree>(
    () =>
      phaseOrder
        .map((phaseName) => ({
          name: phaseName,
          categories: phases
            .filter(
              (phase) =>
                phase.phase === phaseName && phase.cost_category !== null,
            )
            .map((phase) => categoryById.get(phase.cost_category as number))
            .filter((category): category is TimeSheetCostCategory =>
              Boolean(category),
            )
            .filter(
              (category) =>
                (costMastersByCategory.get(category.id)?.length ?? 0) > 0,
            )
            .sort((a, b) => a.name.localeCompare(b.name))
            .map((category) => ({
              category,
              masters: costMastersByCategory.get(category.id) ?? [],
            })),
        }))
        .filter((phase) => phase.categories.length > 0),
    [categoryById, costMastersByCategory, phases],
  );

  const query = search.trim().toLowerCase();
  // A project whose code or description matches keeps its whole tree.
  const visibleProjects = useMemo(
    () =>
      projects
        .map((project) => ({
          project,
          tree:
            !query || getProjectLabel(project).toLowerCase().includes(query)
              ? fullTree
              : filterTree(fullTree, query),
        }))
        .filter(({ tree }) => tree.length > 0),
    [fullTree, projects, query],
  );

  const isExpanded = (key: string) =>
    query ? !collapsedWhileSearching.includes(key) : expandedKeys.includes(key);

  const toggleExpanded = (key: string) => {
    const toggle = (current: string[]) =>
      current.includes(key)
        ? current.filter((item) => item !== key)
        : [...current, key];
    if (query) setCollapsedWhileSearching(toggle);
    else setExpandedKeys(toggle);
  };

  const updateSearch = (value: string) => {
    setSearch(value);
    setCollapsedWhileSearching([]);
  };

  const setProjectSelection = (
    projectId: number,
    ids: number[],
    checked: boolean,
  ) => {
    setSelectedByProject((current) => {
      const existing = new Set(current[projectId] ?? []);
      ids.forEach((id) => {
        if (checked) {
          existing.add(id);
        } else {
          existing.delete(id);
        }
      });

      return {
        ...current,
        [projectId]: Array.from(existing),
      };
    });
  };

  const getSelectionState = (projectId: number, ids: number[]) => {
    const selectedIds = selectedByProject[projectId] ?? [];
    const selectedCount = ids.filter((id) => selectedIds.includes(id)).length;

    return {
      checked: ids.length > 0 && selectedCount === ids.length,
      indeterminate: selectedCount > 0 && selectedCount < ids.length,
    };
  };

  const selectedCount = Object.values(selectedByProject).reduce(
    (total, ids) => total + ids.length,
    0,
  );

  const submitSelection = async () => {
    const payload = Object.entries(selectedByProject).reduce<
      Record<number, number[]>
    >((current, [projectId, ids]) => {
      if (ids.length > 0) {
        current[Number(projectId)] = ids;
      }

      return current;
    }, {});

    await onSubmit(payload);
    setSelectedByProject({});
  };

  const hasTree =
    !loading && !errorMessage && projects.length > 0 && fullTree.length > 0;

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="lg">
      <DialogHeader title="Assign Task To Project" onClose={onClose} />
      <DialogContent sx={assignTaskContentSx(hasTree)}>
        {loading ? (
          <Stack
            alignItems="center"
            justifyContent="center"
            sx={assignTaskLoadingSx}
            spacing={1.5}
          >
            <CircularProgress size={28} />
            <Typography variant="body2" color="text.secondary">
              Loading projects and cost masters...
            </Typography>
          </Stack>
        ) : errorMessage ? (
          <Typography color="error">{errorMessage}</Typography>
        ) : projects.length === 0 ? (
          <Typography color="text.secondary">
            No assigned projects found for the selected week.
          </Typography>
        ) : fullTree.length === 0 ? (
          <Typography color="text.secondary">
            No mapped cost master items found.
          </Typography>
        ) : (
          <>
            <Box sx={assignTaskSearchBarSx}>
              <TextField
                value={search}
                onChange={(event) => updateSearch(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape" && search) {
                    // Clear the search first; a second Escape closes the dialog.
                    event.stopPropagation();
                    updateSearch("");
                  }
                }}
                placeholder="Search projects, phases and tasks"
                autoFocus
                slotProps={{
                  htmlInput: { "aria-label": "Search projects, phases and tasks" },
                  input: {
                    startAdornment: (
                      <InputAdornment position="start">
                        <SearchOutlinedIcon fontSize="small" color="action" />
                      </InputAdornment>
                    ),
                    endAdornment: search ? (
                      <InputAdornment position="end">
                        <IconButton
                          size="small"
                          aria-label="Clear search"
                          onClick={() => updateSearch("")}
                        >
                          <CloseOutlinedIcon fontSize="small" />
                        </IconButton>
                      </InputAdornment>
                    ) : undefined,
                  },
                }}
              />
              {query && (
                <Typography variant="body2" color="text.secondary" role="status">
                  {visibleProjects.length} of {projects.length}{" "}
                  {projects.length === 1 ? "project" : "projects"}
                </Typography>
              )}
            </Box>
            {visibleProjects.length === 0 ? (
              <Typography color="text.secondary">
                No projects or tasks match “{search.trim()}”.
              </Typography>
            ) : (
              <Stack spacing={1}>
                {visibleProjects.map(({ project, tree }) => {
                  const projectKey = `project-${project.id}`;
                  const projectIds = treeIdsOf(tree);
                  const projectState = getSelectionState(project.id, projectIds);

                  return (
                    <Box key={project.id} sx={assignTaskTreeSx}>
                      <Stack
                        direction="row"
                        alignItems="center"
                        spacing={0.5}
                        sx={assignTaskToolbarSx}
                      >
                        <IconButton
                          aria-label={`${isExpanded(projectKey) ? "Collapse" : "Expand"} ${project.code}`}
                          aria-expanded={isExpanded(projectKey)}
                          onClick={() => toggleExpanded(projectKey)}
                        >
                          <RotatingChevron open={isExpanded(projectKey)}>
                            <ExpandMoreOutlinedIcon />
                          </RotatingChevron>
                        </IconButton>
                        <Checkbox
                          checked={projectState.checked}
                          indeterminate={projectState.indeterminate}
                          onChange={(event) =>
                            setProjectSelection(
                              project.id,
                              projectIds,
                              event.target.checked,
                            )
                          }
                        />
                        <AssignmentOutlinedIcon fontSize="small" color="action" />
                        <Typography fontWeight={600}>
                          {getProjectLabel(project)}
                        </Typography>
                      </Stack>
                      <Collapse
                        in={isExpanded(projectKey)}
                        timeout="auto"
                        unmountOnExit
                      >
                        <Stack spacing={0.5} sx={assignTaskMilestoneListSx}>
                          {tree.map((phase) => {
                            const phaseKey = `${project.id}-${phase.name}`;
                            const phaseIds = phaseIdsOf(phase);
                            const phaseState = getSelectionState(
                              project.id,
                              phaseIds,
                            );

                            return (
                              <Box key={phaseKey}>
                                <Stack
                                  direction="row"
                                  alignItems="center"
                                  spacing={0.5}
                                >
                                  <IconButton
                                    aria-label={`${isExpanded(phaseKey) ? "Collapse" : "Expand"} ${phase.name}`}
                                    aria-expanded={isExpanded(phaseKey)}
                                    onClick={() => toggleExpanded(phaseKey)}
                                  >
                                    <RotatingChevron open={isExpanded(phaseKey)}>
                                      <ExpandMoreOutlinedIcon />
                                    </RotatingChevron>
                                  </IconButton>
                                  <Checkbox
                                    checked={phaseState.checked}
                                    indeterminate={phaseState.indeterminate}
                                    onChange={(event) =>
                                      setProjectSelection(
                                        project.id,
                                        phaseIds,
                                        event.target.checked,
                                      )
                                    }
                                  />
                                  <Typography variant="body2" fontWeight={600}>
                                    {phase.name}
                                  </Typography>
                                </Stack>
                                <Collapse
                                  in={isExpanded(phaseKey)}
                                  timeout="auto"
                                  unmountOnExit
                                >
                                  <Stack spacing={0.25} sx={assignTaskTaskListSx}>
                                    {phase.categories.map(({ category, masters }) => {
                                      const categoryKey = `${project.id}-${phase.name}-${category.id}`;
                                      const categoryIds = masters.map(
                                        (costMaster) => costMaster.id,
                                      );
                                      const categoryState = getSelectionState(
                                        project.id,
                                        categoryIds,
                                      );

                                      return (
                                        <Box key={categoryKey}>
                                          <Stack
                                            direction="row"
                                            alignItems="center"
                                            spacing={0.5}
                                          >
                                            <IconButton
                                              aria-label={`${isExpanded(categoryKey) ? "Collapse" : "Expand"} ${category.name ?? "category"}`}
                                              aria-expanded={isExpanded(categoryKey)}
                                              onClick={() =>
                                                toggleExpanded(categoryKey)
                                              }
                                            >
                                              <RotatingChevron open={isExpanded(categoryKey)}>
                                                <ExpandMoreOutlinedIcon />
                                              </RotatingChevron>
                                            </IconButton>
                                            <Checkbox
                                              checked={categoryState.checked}
                                              indeterminate={
                                                categoryState.indeterminate
                                              }
                                              onChange={(event) =>
                                                setProjectSelection(
                                                  project.id,
                                                  categoryIds,
                                                  event.target.checked,
                                                )
                                              }
                                            />
                                            <Typography variant="body2">
                                              {category.name}
                                            </Typography>
                                          </Stack>
                                          <Collapse
                                            in={isExpanded(categoryKey)}
                                            timeout="auto"
                                            unmountOnExit
                                          >
                                            <Stack sx={assignTaskNestedListSx}>
                                              {masters.map((costMaster) => (
                                                <Stack
                                                  key={costMaster.id}
                                                  direction="row"
                                                  alignItems="center"
                                                  spacing={0.5}
                                                >
                                                  <Checkbox
                                                    checked={(
                                                      selectedByProject[
                                                        project.id
                                                      ] ?? []
                                                    ).includes(costMaster.id)}
                                                    onChange={(event) =>
                                                      setProjectSelection(
                                                        project.id,
                                                        [costMaster.id],
                                                        event.target.checked,
                                                      )
                                                    }
                                                  />
                                                  <Typography
                                                    variant="body2"
                                                    color="text.secondary"
                                                  >
                                                    {costMaster.name}
                                                  </Typography>
                                                </Stack>
                                              ))}
                                            </Stack>
                                          </Collapse>
                                        </Box>
                                      );
                                    })}
                                  </Stack>
                                </Collapse>
                              </Box>
                            );
                          })}
                        </Stack>
                      </Collapse>
                    </Box>
                  );
                })}
              </Stack>
            )}
          </>
        )}
      </DialogContent>
      <DialogActions>
        <Button
          variant="contained"
          startIcon={<AssignmentTurnedInOutlinedIcon />}
          disabled={submitting || selectedCount === 0}
          onClick={() => void submitSelection()}
        >
          {submitting ? "Assigning..." : `Assign Selected (${selectedCount})`}
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default AssignCostMasterTasksModal;
