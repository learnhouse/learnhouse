import { useAssignments } from '@components/Contexts/Assignments/AssignmentContext';
import { useAssignmentSubmission, useAssignmentTaskSubmissions } from '@components/Contexts/Assignments/AssignmentSubmissionContext';
import { useAssignmentsTask, useAssignmentsTaskDispatch } from '@components/Contexts/Assignments/AssignmentsTaskContext';
import { useLHSession } from '@components/Contexts/LHSessionContext';
import AssignmentBoxUI from '@components/Objects/Activities/Assignment/AssignmentBoxUI';
import { TEXTAREA } from '@components/Dashboard/Shared/DashKit/DashKit';
import { getAssignmentTask, getAssignmentTaskSubmissionsUser, handleAssignmentTaskSubmission, updateAssignmentTask } from '@services/courses/assignments';
import { getErrorMessage } from '@services/utils/ts/errorMessage';
import { orFailed } from '@services/utils/ts/requests';
import { Warning, Check, RadioButton, Info, ListChecks, Minus, Plus, PlusCircle, X } from '@phosphor-icons/react'
import React, { useEffect, useMemo, useState } from 'react';
import toast from 'react-hot-toast';
import { v4 as uuidv4 } from 'uuid';
import { useTranslation } from 'react-i18next';
import RichText from '@components/Objects/RichText/RichText';
import RichTextField from '@components/Objects/RichText/RichTextField';
import { useQueryClient } from '@tanstack/react-query';
import { queryKeys } from '@/lib/query/keys';
import { applyManualGrade } from './applyManualGrade';
import { serializeSelectedOptions } from './autosaveSerialize';
import {
    QUIZ_GRADING_ALL_OR_NOTHING,
    QUIZ_GRADING_PARTIAL_CREDIT,
    QUIZ_RESPONSE_MULTIPLE,
    QUIZ_RESPONSE_SINGLE,
    QuizGradingMode,
    QuizResponseType,
    resolveQuizGradingMode,
    resolveQuizResponseType,
    scoreQuizQuestion,
} from '@/lib/quiz/modes';

type QuizSchema = {
    questionText: string;
    questionUUID?: string;
    explanation?: string;
    // 'single' = pick one, 'multiple' = select all that apply. Absent on
    // questions authored before the mode existed, so always read it through
    // `questionResponseType`, never directly.
    response_type?: QuizResponseType;
    options: {
        optionUUID?: string;
        text: string;
        fileID: string;
        type: 'text' | 'image' | 'audio' | 'video';
        assigned_right_answer: boolean;
    }[];
};

/** Options the answer key marks correct. 0 when the key was stripped. */
function correctOptionCount(question: QuizSchema): number {
    return (question.options ?? []).filter((option) => !!option.assigned_right_answer).length;
}

/**
 * The response mode of a question. The server stamps `response_type` onto the
 * learner's payload even for legacy questions (the key it would be inferred
 * from is stripped before it reaches the student), so this resolves correctly
 * in every view.
 */
function questionResponseType(question: QuizSchema): QuizResponseType {
    return resolveQuizResponseType(question.response_type, correctOptionCount(question));
}

type QuizSubmitSchema = {
    questions: QuizSchema[];
    submissions: {
        questionUUID: string;
        optionUUID: string;
        answer: boolean
    }[];
    assignment_task_submission_uuid?: string;
};

type TaskQuizObjectProps = {
    view: 'teacher' | 'student' | 'grading';
    user_id?: string; // Only for read-only view
    onGraded?: () => void; // Notify parent (grading view) after an inline grade
    assignmentTaskUUID?: string;
};

type Submission = {
    questionUUID: string;
    optionUUID: string;
    answer: boolean;
};

function TaskQuizObject({ view, assignmentTaskUUID, user_id, onGraded }: TaskQuizObjectProps) {
    const { t } = useTranslation()
    const session = useLHSession() as any;
    const access_token = session?.data?.tokens?.access_token;
    const assignmentTaskState = useAssignmentsTask() as any;
    const assignmentTaskStateHook = useAssignmentsTaskDispatch() as any;
    const assignment = useAssignments() as any;
    const taskSubmissionsMap = useAssignmentTaskSubmissions();
    const queryClient = useQueryClient();
    // Reveal correct answers to the student only after the submission is
    // GRADED AND the teacher opted into it on the assignment. Before grading
    // we still hide the answer key (the assignment hasn't been evaluated yet)
    // and on opt-out we never reveal, so the student sees only their own
    // choices + score.
    const assignmentSubmission = useAssignmentSubmission() as any;
    const submissionIsGraded = Array.isArray(assignmentSubmission)
        && assignmentSubmission.length > 0
        && assignmentSubmission[0].submission_status === 'GRADED';
    // Handed in (SUBMITTED) or graded: answers can no longer be saved, so
    // they can't be edited either; typing would only look like it worked.
    const answersLocked = submissionIsGraded || (Array.isArray(assignmentSubmission)
        && assignmentSubmission.length > 0
        && assignmentSubmission[0].submission_status === 'SUBMITTED');
    const showCorrectAnswers = view === 'student'
        && submissionIsGraded
        && !!assignment?.assignment_object?.show_correct_answers;


    /* TEACHER VIEW CODE */
    const [questions, setQuestions] = useState<QuizSchema[]>([
        { questionText: '', questionUUID: 'question_' + uuidv4(), response_type: QUIZ_RESPONSE_SINGLE, options: [{ text: '', fileID: '', type: 'text', assigned_right_answer: false, optionUUID: 'option_' + uuidv4() }] },
    ]);
    // Lives in the task `contents` (opaque JSON, no column). All-or-nothing is
    // the pre-existing behaviour, so it stays the default for every task that
    // has no stored value.
    const [gradingMode, setGradingMode] = useState<QuizGradingMode>(QUIZ_GRADING_ALL_OR_NOTHING);

    const handleQuestionChange = (index: number, patch: Partial<Pick<QuizSchema, 'questionText' | 'explanation'>>) => {
        setQuestions((prev) => prev.map((question, i) => i === index ? { ...question, ...patch } : question));
    };

    const handleOptionChange = (qIndex: number, oIndex: number, value: string) => {
        const updatedQuestions = [...questions];
        updatedQuestions[qIndex].options[oIndex].text = value;
        setQuestions(updatedQuestions);
    };

    const addOption = (qIndex: number) => {
        const updatedQuestions = [...questions];
        updatedQuestions[qIndex].options.push({ text: '', fileID: '', type: 'text', assigned_right_answer: false, optionUUID: 'option_' + uuidv4() });
        setQuestions(updatedQuestions);
    };

    const removeOption = (qIndex: number, oIndex: number) => {
        const updatedQuestions = [...questions];
        if (updatedQuestions[qIndex].options.length > 1) {
            updatedQuestions[qIndex].options.splice(oIndex, 1);
            setQuestions(updatedQuestions);
        } else {
            toast.error(t('dashboard.assignments.editor.task_editor.quiz.last_option'));
        }
    };

    const addQuestion = () => {
        setQuestions([...questions, { questionText: '', questionUUID: 'question_' + uuidv4(), response_type: QUIZ_RESPONSE_SINGLE, options: [{ text: '', fileID: '', type: 'text', assigned_right_answer: false, optionUUID: 'option_' + uuidv4() }] }]);
    };

    const removeQuestion = (qIndex: number) => {
        const updatedQuestions = [...questions];
        updatedQuestions.splice(qIndex, 1);
        setQuestions(updatedQuestions);
    };

    const toggleOption = (qIndex: number, oIndex: number) => {
        const updatedQuestions = [...questions];
        const question = updatedQuestions[qIndex];
        if (!question) return;
        const wasCorrect = !!question.options[oIndex]?.assigned_right_answer;
        const isSingle = questionResponseType(question) === QUIZ_RESPONSE_SINGLE;
        // On a single-response question the key behaves like a radio group:
        // marking an option correct un-marks whatever was correct before, so
        // the authored key can never contradict the mode the learner is shown.
        updatedQuestions[qIndex] = {
            ...question,
            options: question.options.map((option, index) => {
                if (index === oIndex) return { ...option, assigned_right_answer: !wasCorrect };
                if (isSingle && !wasCorrect) return { ...option, assigned_right_answer: false };
                return option;
            }),
        };
        setQuestions(updatedQuestions);
    };

    const setQuestionResponseType = (qIndex: number, responseType: QuizResponseType) => {
        const updatedQuestions = [...questions];
        const question = updatedQuestions[qIndex];
        if (!question) return;
        let options = question.options;
        if (responseType === QUIZ_RESPONSE_SINGLE) {
            // Switching a multi-correct question to pick-one would otherwise
            // leave a key the learner cannot satisfy. Keep the first correct
            // option and drop the rest explicitly, rather than relying on the
            // grader to sort it out.
            let kept = false;
            options = question.options.map((option) => {
                if (!option.assigned_right_answer) return option;
                if (!kept) {
                    kept = true;
                    return option;
                }
                return { ...option, assigned_right_answer: false };
            });
        }
        updatedQuestions[qIndex] = { ...question, response_type: responseType, options };
        setQuestions(updatedQuestions);
    };

    const saveFC = async () => {
        // Save the quiz to the server
        const values = {
            contents: {
                questions,
                grading_mode: gradingMode,
            },
        };
        const res = await orFailed(updateAssignmentTask(values, assignmentTaskState.assignmentTask.assignment_task_uuid, assignment.assignment_object.assignment_uuid, access_token));
        if (res.success) {
            assignmentTaskStateHook({
                type: 'reload',
            });
            toast.success(t('dashboard.assignments.editor.toasts.task_saved'));
        } else {
            toast.error(getErrorMessage(res.data?.detail, t('dashboard.assignments.editor.toasts.task_save_error')));
        }
    };
    /* TEACHER VIEW CODE */

    /* STUDENT VIEW CODE */
    const [userSubmissions, setUserSubmissions] = useState<QuizSubmitSchema>({
        questions: [],
        submissions: [],
    });

    // Whether the answer key actually reached the client.
    //
    // The API strips `assigned_right_answer` from every option whenever the
    // student is not yet allowed to see it, notably while retries remain
    // (see _student_may_see_answer_key). The client cannot re-derive that rule
    // (it has no attempt_number here), so `showCorrectAnswers` can be true
    // while the key is absent. Rendering the key markers in that state made
    // `undefined` read as "not the right answer", so EVERY option (including
    // the one the learner correctly picked) was labelled "Wrong", even on a
    // 100% submission. Only trust the key when it is genuinely present.
    const answerKeyPresent = useMemo(
        () => questions.some((question) =>
            (question.options ?? []).some((option) => typeof option.assigned_right_answer === 'boolean')
        ),
        [questions]
    );
    const revealAnswerKey = showCorrectAnswers && answerKeyPresent;

    // Did the learner pick this option?
    const isOptionSelected = (questionUUID?: string, optionUUID?: string) =>
        (userSubmissions.submissions ?? []).some(
            (submission) =>
                submission.questionUUID === questionUUID &&
                submission.optionUUID === optionUUID &&
                submission.answer
        );

    const [initialUserSubmissions, setInitialUserSubmissions] = useState<QuizSubmitSchema>({
        questions: [],
        submissions: [],
    });
    const [assignmentTaskOutsideProvider, setAssignmentTaskOutsideProvider] = useState<any>(null);
    // Tracks the task UUID whose server submission we've already hydrated, so we
    // hydrate live answer state exactly once (on first load) and never re-pull
    // it over the learner's in-progress edits on later query refetches.
    const submissionHydratedForRef = React.useRef<string | null>(null);
    // True once the learner has interacted, so an async hydration that resolves
    // after the first edit can't clobber it.
    const interactedRef = React.useRef(false);

    async function chooseOption(qIndex: number, oIndex: number) {
        interactedRef.current = true;
        const updatedSubmissions = [...userSubmissions.submissions];
        const question = questions[qIndex];
        const option = question?.options[oIndex];

        if (!question || !option) return;

        const questionUUID = question.questionUUID;
        const optionUUID = option.optionUUID;

        if (!questionUUID || !optionUUID) return;

        const submissionIndex = updatedSubmissions.findIndex(
            (submission) => submission.questionUUID === questionUUID && submission.optionUUID === optionUUID
        );

        const willBeSelected = submissionIndex === -1
            ? true
            : !updatedSubmissions[submissionIndex].answer;

        if (submissionIndex === -1) {
            updatedSubmissions.push({ questionUUID, optionUUID, answer: true });
        } else {
            // Immutable replace: mutating the element in place would also mutate
            // the shared baseline (initialUserSubmissions) and defeat dirty
            // detection after hydration.
            const prev = updatedSubmissions[submissionIndex];
            updatedSubmissions[submissionIndex] = { ...prev, answer: !prev.answer };
        }

        // Radio semantics on a single-response question: picking an option
        // replaces the previous pick. Clicking the selected option still clears
        // it; there is no other way for the learner to un-answer a question.
        if (willBeSelected && questionResponseType(question) === QUIZ_RESPONSE_SINGLE) {
            for (let i = 0; i < updatedSubmissions.length; i++) {
                const entry = updatedSubmissions[i];
                if (entry.questionUUID === questionUUID && entry.optionUUID !== optionUUID && entry.answer) {
                    updatedSubmissions[i] = { ...entry, answer: false };
                }
            }
        }

        setUserSubmissions({
            ...userSubmissions,
            submissions: updatedSubmissions,
        });
    }

    // Used only by grading view; student view hydrates from useAssignments() context
    async function getAssignmentTaskUI() {
        if (assignmentTaskUUID) {
            const res = await getAssignmentTask(assignmentTaskUUID, access_token);
            if (res.success) {
                setAssignmentTaskOutsideProvider(res.data);
                // A quiz task that was created but never edited has empty
                // contents; grading it must render an empty quiz, not crash.
                setQuestions(Array.isArray(res.data.contents?.questions) ? res.data.contents.questions : []);
                setGradingMode(resolveQuizGradingMode(res.data.contents?.grading_mode));
            }

        }
    }

    function hydrateTaskFromContext() {
        if (!assignmentTaskUUID) return;
        const task = assignment?.assignment_tasks?.find(
            (t: any) => t.assignment_task_uuid === assignmentTaskUUID
        );
        if (task) {
            setAssignmentTaskOutsideProvider(task);
            if (task.contents?.questions) {
                setQuestions(task.contents.questions);
            }
            setGradingMode(resolveQuizGradingMode(task.contents?.grading_mode));
        }
    }

    // Hydrate the student's live answer state from the server exactly ONCE per
    // task (see the ref guard at the call site). Re-running it on every query
    // refetch would overwrite in-progress edits and reset the dirty flag,
    // silently stopping auto-save after the first save.
    function hydrateSubmissionFromBatch(preserveLiveAnswers = false) {
        if (!assignmentTaskUUID) return;
        const sub = taskSubmissionsMap?.[assignmentTaskUUID] ?? null;
        if (sub) {
            // Deep-copy the submissions into two INDEPENDENT states so a later
            // edit to the live answer can never mutate the saved baseline
            // through a shared reference (which previously defeated dirty
            // detection after a refresh).
            const clone = () => ({
                ...sub.task_submission,
                submissions: (sub.task_submission?.submissions ?? []).map((s: any) => ({ ...s })),
                assignment_task_submission_uuid: sub.assignment_task_submission_uuid,
            });
            // Always seed the saved baseline so dirty detection is correct.
            setInitialUserSubmissions(clone());
            if (preserveLiveAnswers) {
                // The learner started answering before the batch resolved, so keep
                // their in-progress answers, but adopt the server submission uuid
                // so their save UPDATES the existing row instead of creating a
                // duplicate.
                setUserSubmissions((prev: any) => ({
                    ...prev,
                    assignment_task_submission_uuid: sub.assignment_task_submission_uuid,
                }));
            } else {
                setUserSubmissions(clone());
            }
        }
    }



    const submitFC = async (opts?: { silent?: boolean }) => {
        // Ensure all questions and options have submissions
        const updatedSubmissions: Submission[] = questions.flatMap(question => {
            return question.options.map(option => {
                const existingSubmission = userSubmissions.submissions.find(
                    submission => submission.questionUUID === question.questionUUID && submission.optionUUID === option.optionUUID
                );
                
                return existingSubmission || {
                    questionUUID: question.questionUUID || '',
                    optionUUID: option.optionUUID || '',
                    answer: false // Mark unsubmitted options as false
                };
            });
        });

        // Update userSubmissions with the complete set of submissions
        const updatedUserSubmissions: QuizSubmitSchema = {
            ...userSubmissions,
            submissions: updatedSubmissions
        };

        // Save the quiz to the server
        const values = {
            assignment_task_submission_uuid: userSubmissions.assignment_task_submission_uuid || null,
            task_submission: updatedUserSubmissions,
            grade: 0,
            task_submission_grade_feedback: '',
        };

        if (assignmentTaskUUID) {
            const res = await handleAssignmentTaskSubmission(values, assignmentTaskUUID, assignment.assignment_object.assignment_uuid, access_token);
            if (res.success) {
                if (!opts?.silent) {
                    assignmentTaskStateHook({ type: 'reload' });
                    toast.success(t('dashboard.assignments.editor.toasts.task_saved'));
                }
                const savedUUID = res.data?.assignment_task_submission_uuid || userSubmissions.assignment_task_submission_uuid;
                // Baseline = exactly the payload we persisted.
                setInitialUserSubmissions({ ...updatedUserSubmissions, assignment_task_submission_uuid: savedUUID });
                // Live = the LATEST answers (from prev), re-completed to the same
                // shape. Never revert to the call-time snapshot; that would erase
                // any selection the learner made during the save round-trip. If a
                // mid-flight change exists, live stays ahead of baseline so the
                // dirty flag re-asserts and the next auto-save persists it.
                setUserSubmissions(prev => ({
                    ...prev,
                    assignment_task_submission_uuid: savedUUID,
                    submissions: questions.flatMap(question =>
                        question.options.map(option => {
                            const existing = prev.submissions.find(
                                s => s.questionUUID === question.questionUUID && s.optionUUID === option.optionUUID
                            );
                            return existing || {
                                questionUUID: question.questionUUID || '',
                                optionUUID: option.optionUUID || '',
                                answer: false,
                            };
                        })
                    ),
                }));
                // Silent auto-saves skip the refetch: it isn't needed for a
                // draft save and would re-hydrate the batch every ~1s. They
                // must still PATCH the cache though: with staleTime 60_000 the
                // batch query otherwise keeps serving the page-load snapshot,
                // so a remount (task retry, tab switch, route change) re-seeded
                // the baseline from pre-autosave data and overwrote answers
                // that were already on the server.
                if (!opts?.silent) {
                    queryClient.invalidateQueries({ queryKey: queryKeys.assignments.taskSubmission(assignment.assignment_object.assignment_uuid) });
                } else {
                    queryClient.setQueryData(
                        queryKeys.assignments.taskSubmission(assignment.assignment_object.assignment_uuid),
                        (old: any) => {
                            // Only patch an existing map, never fabricate one, or a
                            // task with no fetched batch would hydrate from thin air.
                            if (!old || typeof old !== 'object') return old;
                            const previous = old[assignmentTaskUUID] ?? {};
                            return {
                                ...old,
                                [assignmentTaskUUID]: {
                                    ...previous,
                                    assignment_task_submission_uuid: savedUUID,
                                    task_submission: updatedUserSubmissions,
                                },
                            };
                        }
                    );
                }
                return true;
            } else {
                if (!opts?.silent) toast.error(t('dashboard.assignments.editor.toasts.task_save_error'));
                return false;
            }
        }
        return true;
    };

    /* STUDENT VIEW CODE */

    /* GRADING VIEW CODE */
    const [userSubmissionObject, setUserSubmissionObject] = useState<any>(null);
    async function getAssignmentTaskSubmissionFromIdentifiedUserUI() {
        if (assignmentTaskUUID && user_id) {
            const res = await getAssignmentTaskSubmissionsUser(assignmentTaskUUID, user_id, assignment.assignment_object.assignment_uuid, access_token);
            if (res.success) {
                // A learner who never answered this task has no submissions
                // array; keep the shape the render code relies on.
                const hydrated = {
                    ...res.data.task_submission,
                    questions: res.data.task_submission?.questions ?? [],
                    submissions: Array.isArray(res.data.task_submission?.submissions) ? res.data.task_submission.submissions : [],
                    assignment_task_submission_uuid: res.data.assignment_task_submission_uuid
                };
                setUserSubmissions(hydrated);
                setUserSubmissionObject(res.data);
                setInitialUserSubmissions(hydrated);
            }

        }
    }

    async function gradeCustomFC(grade: number, feedback?: string) {
        // Without an existing submission row there is nothing to grade: the API
        // would fall through to a branch keyed on the SUBMITTER (here the
        // instructor), writing the grade onto the instructor's own row where it
        // is forced to 0, while the UI toasted success and the learner's grade
        // never moved. `userSubmissions` is seeded with a truthy default object
        // in this component, so the uuid field itself must be checked.
        if (!userSubmissions?.assignment_task_submission_uuid) {
            toast.error(t('dashboard.assignments.editor.toasts.no_submission_to_grade', {
                defaultValue: 'This student has no submission for this task yet, there is nothing to grade.',
            }));
            return;
        }
        await applyManualGrade({
            grade,
            feedback,
            maxPoints: assignmentTaskOutsideProvider?.max_grade_value || 100,
            assignmentTaskUUID,
            assignmentUUID: assignment.assignment_object.assignment_uuid,
            accessToken: access_token,
            username: session?.data?.user?.username,
            assignmentTaskSubmissionUUID: userSubmissions.assignment_task_submission_uuid,
            taskSubmissionPayload: userSubmissions,
            onSuccess: () => { getAssignmentTaskSubmissionFromIdentifiedUserUI(); onGraded?.(); },
        });
    }

    async function gradeFC() {
        if (assignmentTaskUUID) {
            // Same trap as the manual path: auto-grading a task the student
            // never submitted has no row to target, so the write lands on the
            // instructor's own (0-scored) row while the toast claims success.
            if (!userSubmissions?.assignment_task_submission_uuid) {
                toast.error(t('dashboard.assignments.editor.toasts.no_submission_to_grade', {
                    defaultValue: 'This student has no submission for this task yet, there is nothing to grade.',
                }));
                return;
            }
            const maxPoints = assignmentTaskOutsideProvider?.max_grade_value || 100;
            // Grade PER QUESTION (mirrors the server's _grade_quiz_task, which
            // shares its scoring rules with `scoreQuizQuestion` in
            // @/lib/quiz/modes). Per-option scoring gave phantom credit for
            // unanswered questions (unselected wrong options "matched"). A
            // question with no correct option is skipped by the server too (a
            // blank submission would "match" an all-false key), so exclude it
            // here or this preview grade drops below the server's.
            const gradableQuestions = questions.filter(
                (q) => (q.options?.length ?? 0) > 0 && q.options.some((o) => !!o.assigned_right_answer)
            );
            let earnedScore = 0;

            gradableQuestions.forEach((question) => {
                const outcomes = question.options.map((option) => {
                    const submission = userSubmissions.submissions.find(
                        (sub) => sub.questionUUID === question.questionUUID && sub.optionUUID === option.optionUUID
                    );
                    return {
                        correct: !!option.assigned_right_answer,
                        selected: !!submission?.answer,
                    };
                });
                earnedScore += scoreQuizQuestion(outcomes, questionResponseType(question), gradingMode);
            });

            const finalGrade = gradableQuestions.length > 0
                ? Math.round((earnedScore / gradableQuestions.length) * maxPoints)
                : 0;

            // Save the grade to the server
            const values = {
                assignment_task_submission_uuid: userSubmissions.assignment_task_submission_uuid,
                task_submission: userSubmissions,
                grade: finalGrade,
                task_submission_grade_feedback: 'Auto graded by system',
                manually_graded: false,
            };

            const res = await handleAssignmentTaskSubmission(values, assignmentTaskUUID, assignment.assignment_object.assignment_uuid, access_token);
            if (res.success) {
                getAssignmentTaskSubmissionFromIdentifiedUserUI();
                toast.success(t('dashboard.assignments.editor.grading.graded_success', { grade: finalGrade }));
            } else {
                toast.error(t('dashboard.assignments.editor.grading.graded_error'));
            }
        }
    }



    /* GRADING VIEW CODE */

    useEffect(() => {
        assignmentTaskStateHook({
            setSelectedAssignmentTaskUUID: assignmentTaskUUID,
        });
        // Teacher area
        if (view == 'teacher' && assignmentTaskState.assignmentTask.contents?.questions) {
            setQuestions(assignmentTaskState.assignmentTask.contents.questions);
            setGradingMode(resolveQuizGradingMode(assignmentTaskState.assignmentTask.contents?.grading_mode));
        }
        // Student area: hydrate from already-fetched context payloads.
        else if (view == 'student') {
            hydrateTaskFromContext();
            // Hydrate the saved submission once, when the batch first resolves.
            // This runs even if the learner already started answering: the
            // baseline + submission uuid are always adopted (so saves target the
            // right row and dirty detection works), while their live answers are
            // preserved. Re-hydrating on later refetches is still skipped so it
            // never clobbers in-progress work.
            if (submissionHydratedForRef.current !== assignmentTaskUUID && taskSubmissionsMap !== null) {
                hydrateSubmissionFromBatch(interactedRef.current);
                submissionHydratedForRef.current = assignmentTaskUUID ?? null;
            }
        }

        // Grading area: per-task fetches are fine here (one task at a time).
        else if (view == 'grading') {
            getAssignmentTaskUI();
            getAssignmentTaskSubmissionFromIdentifiedUserUI();

        }
    }, [assignmentTaskState, assignment, assignmentTaskStateHook, access_token, taskSubmissionsMap]);

    if (questions && questions.length >= 0) {
        return (
            <AssignmentBoxUI submitFC={submitFC} saveFC={saveFC} gradeFC={gradeFC} gradeCustomFC={gradeCustomFC} view={view} currentPoints={userSubmissionObject?.grade} currentFeedback={userSubmissionObject?.task_submission_grade_feedback} maxPoints={assignmentTaskOutsideProvider?.max_grade_value} dirtyValue={serializeSelectedOptions(userSubmissions.submissions)} savedValue={serializeSelectedOptions(initialUserSubmissions.submissions)} taskUUID={assignmentTaskUUID} type="quiz" autoGradable={true}>
                {view === 'teacher' && (
                    <div className="flex flex-wrap gap-2 items-center mb-4 py-2 px-3 bg-white rounded-md nice-shadow">
                        <p className="text-xs font-bold text-slate-500">{t('assignments.quiz.grading_mode_label')}</p>
                        <div className="flex gap-1" role="group" aria-label={t('assignments.quiz.grading_mode_label')}>
                            {([QUIZ_GRADING_ALL_OR_NOTHING, QUIZ_GRADING_PARTIAL_CREDIT] as QuizGradingMode[]).map((mode) => (
                                <button
                                    key={mode}
                                    type="button"
                                    aria-pressed={gradingMode === mode}
                                    onClick={() => setGradingMode(mode)}
                                    className={`text-xs font-bold px-2 py-0.5 rounded-md transition-all ease-linear ${gradingMode === mode
                                        ? 'bg-slate-800 text-white'
                                        : 'bg-slate-100 text-slate-500 hover:bg-slate-200'
                                        }`}
                                >
                                    {mode === QUIZ_GRADING_ALL_OR_NOTHING
                                        ? t('assignments.quiz.grading_all_or_nothing')
                                        : t('assignments.quiz.grading_partial_credit')}
                                </button>
                            ))}
                        </div>
                        <p className="text-[11px] text-slate-400 basis-full sm:basis-auto">
                            {gradingMode === QUIZ_GRADING_PARTIAL_CREDIT
                                ? t('assignments.quiz.grading_partial_credit_hint')
                                : t('assignments.quiz.grading_all_or_nothing_hint')}
                        </p>
                    </div>
                )}
                <div className="flex flex-col space-y-6">
                    {questions && questions.map((question, qIndex) => {
                        const responseType = questionResponseType(question);
                        const isSingleResponse = responseType === QUIZ_RESPONSE_SINGLE;
                        const hasNoCorrectOption = correctOptionCount(question) === 0;
                        const optionsGroupLabel = `${question.questionText || t('assignments.quiz.question_fallback_label', { defaultValue: 'Question' })}: ${isSingleResponse ? t('assignments.quiz.select_one') : t('assignments.quiz.select_all_that_apply')}`;
                        return (
                        <div key={qIndex} className="flex flex-col space-y-1.5">
                            <div className="flex space-x-2 items-center">
                                {view === 'teacher' ? (
                                    <RichTextField text={question.questionText} className="w-full" textClassName="w-full px-3 text-neutral-600 bg-[#00008b00] border-2 border-gray-200 rounded-md border-dotted text-sm font-bold">
                                        <textarea
                                            value={question.questionText}
                                            onChange={(e) => handleQuestionChange(qIndex, { questionText: e.target.value })}
                                            placeholder={t('dashboard.assignments.editor.task_editor.quiz.question')}
                                            rows={Math.min(10, (question.questionText ?? '').split('\n').length)}
                                            className="w-full px-3 text-neutral-600 bg-[#00008b00] border-2 border-gray-200 rounded-md border-dotted text-sm font-bold resize-none [field-sizing:content]"
                                        />
                                    </RichTextField>
                                ) : view === 'student' ? (
                                    <p className="w-full text-[15px] font-semibold leading-snug text-neutral-900">
                                        <RichText text={question.questionText} />
                                    </p>
                                ) : (
                                    <p className="w-full px-3 text-neutral-600 bg-[#00008b00] border-2 border-gray-200 rounded-md border-dotted text-sm font-bold">
                                        <RichText text={question.questionText} />
                                    </p>
                                )}
                                {view === 'teacher' && (
                                    <div
                                        className="w-[20px] flex-none flex items-center h-[20px] rounded-lg bg-slate-200/60 text-slate-500 hover:bg-slate-300 text-sm transition-all ease-linear cursor-pointer"
                                        onClick={() => removeQuestion(qIndex)}
                                    >
                                        <Minus size={12} className="mx-auto" />
                                    </div>
                                )}
                            </div>
                            {view === 'teacher' && (
                                <div className="flex flex-wrap gap-1 items-center px-1">
                                    {([QUIZ_RESPONSE_SINGLE, QUIZ_RESPONSE_MULTIPLE] as QuizResponseType[]).map((mode) => (
                                        <button
                                            key={mode}
                                            type="button"
                                            aria-pressed={responseType === mode}
                                            onClick={() => setQuestionResponseType(qIndex, mode)}
                                            className={`flex items-center space-x-1 text-[11px] font-bold px-2 py-0.5 rounded-md transition-all ease-linear ${responseType === mode
                                                ? 'bg-slate-800 text-white'
                                                : 'bg-slate-100 text-slate-500 hover:bg-slate-200'
                                                }`}
                                        >
                                            {mode === QUIZ_RESPONSE_SINGLE ? <RadioButton size={11} /> : <ListChecks size={11} />}
                                            <span>
                                                {mode === QUIZ_RESPONSE_SINGLE
                                                    ? t('assignments.quiz.response_type_single')
                                                    : t('assignments.quiz.response_type_multiple')}
                                            </span>
                                        </button>
                                    ))}
                                    {hasNoCorrectOption && (
                                        // Non-blocking: the server skips a question with no
                                        // correct option entirely, so the teacher should know
                                        // it will not count, but they may still be mid-edit.
                                        <span className="flex items-center space-x-1 text-[11px] font-bold px-2 py-0.5 rounded-md bg-amber-100 text-amber-700">
                                            <Warning size={11} />
                                            <span>{t('assignments.quiz.no_correct_option_warning')}</span>
                                        </span>
                                    )}
                                </div>
                            )}
                            {view !== 'teacher' && !isSingleResponse && (
                                <p className={`text-[11px] font-bold text-slate-500 flex items-center space-x-1 ${view === 'student' ? 'pb-1' : 'px-1'}`}>
                                    <ListChecks size={11} />
                                    <span>{t('assignments.quiz.select_all_that_apply')}</span>
                                </p>
                            )}
                            <div
                                className="flex flex-col space-y-2"
                                role={view === 'student' ? (isSingleResponse ? 'radiogroup' : 'group') : undefined}
                                aria-label={view === 'student' ? optionsGroupLabel : undefined}
                            >
                                {question.options.map((option, oIndex) => view === 'student' ? (
                                    <StudentQuizOption
                                        key={oIndex}
                                        letter={String.fromCharCode(65 + oIndex)}
                                        text={option.text}
                                        single={isSingleResponse}
                                        selected={isOptionSelected(question.questionUUID, option.optionUUID)}
                                        locked={answersLocked}
                                        verdict={revealAnswerKey ? (option.assigned_right_answer ? 'correct' : 'wrong') : undefined}
                                        onChoose={() => chooseOption(qIndex, oIndex)}
                                        correctLabel={t('assignments.quiz.correct_answer')}
                                        incorrectLabel={t('assignments.quiz.incorrect_answer')}
                                    />
                                ) : (
                                    <div className="flex" key={oIndex}>
                                        <div
                                            className="answer outline outline-3 outline-white pe-2 shadow-sm w-full flex items-center space-x-2 hover:bg-opacity-100 hover:shadow-md rounded-lg bg-white text-sm duration-150 ease-linear nice-shadow min-h-[30px]"
                                        >
                                            <div className="font-bold text-base flex flex-none items-center self-stretch w-[40px] rounded-s-md text-slate-800 bg-slate-100/80">
                                                <p className="mx-auto font-bold text-sm">{String.fromCharCode(65 + oIndex)}</p>
                                            </div>
                                            {view === 'teacher' ? (
                                                <RichTextField bareUrls={false} text={option.text} className="w-full mx-2 py-0.5" textClassName="w-full px-3 pe-6 text-neutral-600 bg-[#00008b00] border-2 border-gray-200 rounded-md border-dotted text-sm font-bold">
                                                    <input
                                                        type="text"
                                                        value={option.text}
                                                        onChange={(e) => handleOptionChange(qIndex, oIndex, e.target.value)}
                                                        placeholder={t('dashboard.assignments.editor.task_editor.quiz.option')}
                                                        className="w-full px-3 pe-6 text-neutral-600 bg-[#00008b00] border-2 border-gray-200 rounded-md border-dotted text-sm font-bold"
                                                    />
                                                </RichTextField>
                                            ) : (
                                                <p className="w-full mx-2 px-3 pe-6 text-neutral-600 bg-[#00008b00] text-sm font-bold">
                                                    <RichText text={option.text} bareUrls={false} />
                                                </p>
                                            )}
                                            {view === 'teacher' && (
                                                <>
                                                    <div
                                                        className={`w-fit flex-none flex text-xs px-2 py-0.5 space-x-1 items-center h-fit rounded-lg ${option.assigned_right_answer ? 'bg-lime-200 text-lime-600' : 'bg-rose-200/60 text-rose-500'
                                                            } hover:bg-lime-300 text-sm transition-all ease-linear cursor-pointer`}
                                                        onClick={() => toggleOption(qIndex, oIndex)}
                                                    >
                                                        {option.assigned_right_answer ? <Check size={12} className="mx-auto" /> : <X size={12} className="mx-auto" />}
                                                        {option.assigned_right_answer ? (
                                                            <p className="mx-auto font-bold text-xs">{t('dashboard.assignments.editor.task_editor.quiz.true')}</p>
                                                        ) : (
                                                            <p className="mx-auto font-bold text-xs">{t('dashboard.assignments.editor.task_editor.quiz.false')}</p>
                                                        )}
                                                    </div>
                                                    <div
                                                        className="w-[20px] flex-none flex items-center h-[20px] rounded-lg bg-slate-200/60 text-slate-500 hover:bg-slate-300 text-sm transition-all ease-linear cursor-pointer"
                                                        onClick={() => removeOption(qIndex, oIndex)}
                                                    >
                                                        <Minus size={12} className="mx-auto" />
                                                    </div>
                                                </>
                                            )}
                                            {view === 'grading' && (
                                                <>
                                                    <div
                                                        className={`w-fit flex-none flex text-xs px-2 py-0.5 space-x-1 items-center h-fit rounded-lg ${option.assigned_right_answer ? 'bg-lime-200 text-lime-600' : 'bg-rose-200/60 text-rose-500'
                                                            } hover:bg-lime-300 text-sm transition-all ease-linear cursor-pointer`}
                                                    >
                                                        {option.assigned_right_answer ? <Check size={12} className="mx-auto" /> : <X size={12} className="mx-auto" />}
                                                        {option.assigned_right_answer ? (
                                                            <p className="mx-auto font-bold text-xs">{t('dashboard.assignments.editor.task_editor.quiz.marked_true')}</p>
                                                        ) : (
                                                            <p className="mx-auto font-bold text-xs">{t('dashboard.assignments.editor.task_editor.quiz.marked_false')}</p>
                                                        )}
                                                    </div>

                                                </>
                                            )}
                                            {view === 'grading' && (
                                                // Marks what the LEARNER chose. The answer key is already
                                                // shown by the "Marked as True/False" badge above, so a
                                                // cross on every unchosen option only added noise.
                                                <div className={`w-[20px] flex-none flex items-center h-[20px] ${isSingleResponse ? 'rounded-full' : 'rounded-md'} ${
                                                    isOptionSelected(question.questionUUID, option.optionUUID)
                                                        ? "bg-green-200/60 text-green-500"
                                                        : "bg-slate-200/60 text-slate-500"
                                                } text-sm`}>
                                                    {isOptionSelected(question.questionUUID, option.optionUUID) && (
                                                        <Check size={12} className="mx-auto" />
                                                    )}
                                                </div>
                                            )}

                                        </div>
                                        {view === 'teacher' && questions[qIndex].options.length <= 4 && (
                                            // Every row keeps the add button's slot so the answers and
                                            // their True/False chips line up; only the last row shows it.
                                            <div
                                                className={`flex justify-center mx-auto px-2 ${oIndex === question.options.length - 1 ? '' : 'invisible'}`}
                                                aria-hidden={oIndex === question.options.length - 1 ? undefined : true}
                                            >
                                                <div
                                                    className="outline text-xs outline-3 outline-white px-2 shadow-sm w-full flex items-center h-[30px] hover:bg-opacity-100 hover:shadow-md rounded-lg bg-white duration-150 cursor-pointer ease-linear nice-shadow"
                                                    onClick={oIndex === question.options.length - 1 ? () => addOption(qIndex) : undefined}
                                                >
                                                    <Plus size={14} className="inline-block" />
                                                    <span></span>
                                                </div>
                                            </div>
                                        )}
                                    </div>
                                ))}
                            </div>
                            {view === 'teacher' ? (
                                <label className="flex flex-col gap-1 text-xs text-neutral-600">
                                    {t('editor.blocks_v2.quiz.explanation')}
                                    <RichTextField text={question.explanation} textClassName={TEXTAREA}>
                                        <textarea
                                            className={TEXTAREA}
                                            rows={2}
                                            maxLength={2000}
                                            value={question.explanation ?? ''}
                                            onChange={(e) => handleQuestionChange(qIndex, { explanation: e.target.value })}
                                            placeholder={t('dashboard.assignments.editor.task_editor.short_answer.explanation_placeholder')}
                                        />
                                    </RichTextField>
                                </label>
                            ) : revealAnswerKey && question.explanation ? (
                                <div className="rounded-xl bg-neutral-50 px-3 py-2 text-sm text-neutral-700">
                                    <p className="text-xs font-semibold">{t('editor.blocks_v2.quiz.explanation')}</p>
                                    <p dir="auto"><RichText text={question.explanation} /></p>
                                </div>
                            ) : null}
                        </div>
                        );
                    })}
                </div>
                {view === 'teacher' && questions.length <= 5 && (
                    <div className="flex justify-center mx-auto px-2">
                        <div
                            className="flex w-full my-2 py-2 px-4 bg-white text-slate text-xs rounded-md nice-shadow hover:shadow-xs cursor-pointer space-x-3 items-center transition duration-150 ease-linear"
                            onClick={addQuestion}
                        >
                            <PlusCircle size={14} className="inline-block" />
                            <span>{t('dashboard.assignments.editor.task_editor.quiz.add_question')}</span>
                        </div>
                    </div>
                )}
            </AssignmentBoxUI>
        );
    }
    else {
        return <div className='flex flex-row space-x-2 text-sm items-center'>
            <Info size={12} />
            <p>{t('dashboard.assignments.editor.task_editor.quiz.no_questions')}</p>
        </div>;
    }
}

// One answer choice as the learner sees it: a full-width row with its letter,
// the option text and a radio/checkbox mark. After grading (when the key is
// revealed) chosen rows turn green or red and a missed right answer is outlined.
function StudentQuizOption(props: {
    letter: string
    text: string
    single: boolean
    selected: boolean
    locked: boolean
    verdict?: 'correct' | 'wrong'
    onChoose: () => void
    correctLabel: string
    incorrectLabel: string
}) {
    const { letter, text, single, selected, locked, verdict, onChoose } = props
    const chosenRight = verdict === 'correct' && selected
    const chosenWrong = verdict === 'wrong' && selected
    const missedRight = verdict === 'correct' && !selected
    const tone = chosenRight
        ? 'border-emerald-400 bg-emerald-50/70'
        : chosenWrong
            ? 'border-rose-300 bg-rose-50/70'
            : missedRight
                ? 'border-emerald-300 border-dashed bg-white'
                : selected
                    ? 'border-teal-500 bg-teal-50/60 ring-1 ring-teal-500'
                    : 'border-neutral-200 bg-white hover:border-neutral-300 hover:bg-neutral-50'
    const chip = chosenRight
        ? 'bg-emerald-500 text-white'
        : chosenWrong
            ? 'bg-rose-500 text-white'
            : selected
                ? 'bg-teal-600 text-white'
                : 'bg-neutral-100 text-neutral-600'
    const mark = chosenWrong ? 'border-rose-500 bg-rose-500 text-white'
        : selected ? (chosenRight ? 'border-emerald-500 bg-emerald-500 text-white' : 'border-teal-600 bg-teal-600 text-white')
            : 'border-neutral-300 bg-white'

    return (
        <div
            role={single ? 'radio' : 'checkbox'}
            aria-checked={selected}
            aria-disabled={locked || undefined}
            tabIndex={locked ? undefined : 0}
            onClick={() => { if (!locked) onChoose() }}
            onKeyDown={(e) => {
                if (locked) return
                if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
                    e.preventDefault()
                    onChoose()
                }
            }}
            className={`flex w-full min-h-[52px] md:min-h-[48px] items-center gap-3 rounded-xl border px-3 py-2.5 text-start transition-colors outline-none focus-visible:ring-2 focus-visible:ring-teal-500/40 ${tone} ${locked ? '' : 'cursor-pointer select-none active:scale-[0.99]'}`}
        >
            <span className={`flex h-7 w-7 flex-none items-center justify-center rounded-lg text-xs font-bold transition-colors ${chip}`}>{letter}</span>
            <span className='flex-1 min-w-0 text-[15px] md:text-sm font-medium leading-snug text-neutral-800 break-words'><RichText text={text} bareUrls={false} /></span>
            {(chosenRight || missedRight) && (
                <span className='flex flex-none items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-700'>
                    <Check size={11} />{props.correctLabel}
                </span>
            )}
            {chosenWrong && (
                <span className='flex flex-none items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-700'>
                    <X size={11} />{props.incorrectLabel}
                </span>
            )}
            <span
                aria-hidden='true'
                className={`flex h-5 w-5 flex-none items-center justify-center border-2 transition-colors ${single ? 'rounded-full' : 'rounded-md'} ${mark}`}
            >
                {selected && (single ? <span className='h-2 w-2 rounded-full bg-white' /> : <Check size={12} weight="bold" />)}
            </span>
        </div>
    )
}

export default TaskQuizObject;
