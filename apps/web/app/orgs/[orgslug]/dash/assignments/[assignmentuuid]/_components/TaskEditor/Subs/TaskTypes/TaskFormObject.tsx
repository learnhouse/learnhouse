import { useAssignments } from '@components/Contexts/Assignments/AssignmentContext';
import { useAssignmentSubmission, useAssignmentTaskSubmissions } from '@components/Contexts/Assignments/AssignmentSubmissionContext';
import { useAssignmentsTask, useAssignmentsTaskDispatch } from '@components/Contexts/Assignments/AssignmentsTaskContext';
import { useLHSession } from '@components/Contexts/LHSessionContext';
import AssignmentBoxUI from '@components/Objects/Activities/Assignment/AssignmentBoxUI';
import { answerInputClass } from '@components/Objects/Activities/Assignment/assignmentUI'
import { getAssignmentTask, getAssignmentTaskSubmissionsUser, handleAssignmentTaskSubmission, updateAssignmentTask } from '@services/courses/assignments';
import { getErrorMessage } from '@services/utils/ts/errorMessage';
import { orFailed } from '@services/utils/ts/requests';
import { Check, Info, Minus, Plus, PlusCircle, X, TextT } from '@phosphor-icons/react'
import React, { useEffect, useMemo, useState } from 'react';
import toast from 'react-hot-toast';
import { v4 as uuidv4 } from 'uuid';
import { useTranslation } from 'react-i18next';
import RichText from '@components/Objects/RichText/RichText';
import RichTextField from '@components/Objects/RichText/RichTextField';
import { useQueryClient } from '@tanstack/react-query';
import { queryKeys } from '@/lib/query/keys';
import { applyManualGrade } from './applyManualGrade';
import { serializeBlankAnswers } from './autosaveSerialize'

type FormSchema = {
    questionText: string;
    questionUUID?: string;
    blanks: {
        blankUUID?: string;
        placeholder: string;
        correctAnswer: string;
        hint?: string;
    }[];
};

type FormSubmitSchema = {
    questions: FormSchema[];
    submissions: {
        questionUUID: string;
        blankUUID: string;
        answer: string;
    }[];
    assignment_task_submission_uuid?: string;
};

type TaskFormObjectProps = {
    view: 'teacher' | 'student' | 'grading';
    assignmentTaskUUID: string;
    user_id?: string;
    onGraded?: () => void;
};

function TaskFormObject({ view, assignmentTaskUUID, user_id, onGraded }: TaskFormObjectProps) {
    const { t } = useTranslation()
    const session = useLHSession() as any;
    const access_token = session?.data?.tokens?.access_token;
    const assignmentTaskState = useAssignmentsTask() as any;
    const assignmentTaskStateHook = useAssignmentsTaskDispatch() as any;
    const assignment = useAssignments() as any;
    const taskSubmissionsMap = useAssignmentTaskSubmissions();
    const queryClient = useQueryClient();
    // Reveal correct answers only after the submission is GRADED AND the
    // teacher opted in on the assignment. See TaskQuizObject for the same
    // pattern; keep these consistent across task types.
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

    // Anti-paste guard for student inputs. Only active when the teacher
    // enabled anti_copy_paste on the assignment AND we're in the student view.
    const antiPasteEnabled =
        view === 'student' && !!assignment?.assignment_object?.anti_copy_paste;
    const handlePaste = (e: React.ClipboardEvent<HTMLInputElement>) => {
        if (!antiPasteEnabled) return;
        e.preventDefault();
        toast.error(t('dashboard.assignments.editor.task_editor.general.paste_blocked'));
    };

    /* TEACHER VIEW CODE */
    const [questions, setQuestions] = useState<FormSchema[]>(
        view === 'teacher' ? [
            { 
                questionText: '', 
                questionUUID: 'question_' + uuidv4(), 
                blanks: [{ 
                    placeholder: t('dashboard.assignments.editor.task_editor.form.default_blank_placeholder'), 
                    correctAnswer: '', 
                    hint: '',
                    blankUUID: 'blank_' + uuidv4() 
                }] 
            },
        ] : []
    );

    // Did the answer key actually reach the client?
    //
    // The API strips `blanks[].correctAnswer` from the task payload whenever the
    // student isn't allowed to see it yet, notably while retry attempts remain
    // (see _student_may_see_answer_key; max_retries=0 means unlimited, so it
    // never reveals). The client can't re-derive that rule (it has no
    // attempt_number here), so `showCorrectAnswers` can be true while the key is
    // absent, and the reveal chip would then render an empty
    // "Expected answer:". Trust the key only when it is genuinely present.
    const answerKeyPresent = useMemo(
        () => questions.some((question) =>
            (question.blanks ?? []).some((blank) => typeof blank.correctAnswer === 'string')
        ),
        [questions]
    );
    const revealAnswerKey = showCorrectAnswers && answerKeyPresent;

    const handleQuestionChange = (index: number, value: string) => {
        const updatedQuestions = [...questions];
        updatedQuestions[index].questionText = value;
        setQuestions(updatedQuestions);
    };

    const handleBlankChange = (qIndex: number, bIndex: number, field: 'placeholder' | 'correctAnswer' | 'hint', value: string) => {
        const updatedQuestions = [...questions];
        updatedQuestions[qIndex].blanks[bIndex][field] = value;
        setQuestions(updatedQuestions);
    };

    const addBlank = (qIndex: number) => {
        const updatedQuestions = [...questions];
        updatedQuestions[qIndex].blanks.push({ 
            placeholder: t('dashboard.assignments.editor.task_editor.form.default_blank_placeholder'), 
            correctAnswer: '', 
            hint: '',
            blankUUID: 'blank_' + uuidv4() 
        });
        setQuestions(updatedQuestions);
    };

    const removeBlank = (qIndex: number, bIndex: number) => {
        const updatedQuestions = [...questions];
        if (updatedQuestions[qIndex].blanks.length > 1) {
            updatedQuestions[qIndex].blanks.splice(bIndex, 1);
            setQuestions(updatedQuestions);
        } else {
            toast.error(t('dashboard.assignments.editor.task_editor.form.last_blank'));
        }
    };

    const addQuestion = () => {
        setQuestions([...questions, { 
            questionText: '', 
            questionUUID: 'question_' + uuidv4(), 
            blanks: [{ 
                placeholder: t('dashboard.assignments.editor.task_editor.form.default_blank_placeholder'), 
                correctAnswer: '', 
                hint: '',
                blankUUID: 'blank_' + uuidv4() 
            }] 
        }]);
    };

    const removeQuestion = (qIndex: number) => {
        const updatedQuestions = [...questions];
        updatedQuestions.splice(qIndex, 1);
        setQuestions(updatedQuestions);
    };

    const saveFC = async () => {
        // Save the form to the server
        const values = {
            contents: {
                questions,
            },
        };
        const res = await orFailed(updateAssignmentTask(values, assignmentTaskState.assignmentTask.assignment_task_uuid, assignment.assignment_object.assignment_uuid, access_token));
        if (res.success) {
            assignmentTaskStateHook({
                type: 'reload',
            });
            toast.success(t('dashboard.assignments.editor.toasts.task_saved'));
        } else {
            console.error('Save error:', res);
            toast.error(getErrorMessage(res.data?.detail, t('dashboard.assignments.editor.toasts.task_save_error')));
        }
    };

    /* STUDENT VIEW CODE */
    const [userSubmissions, setUserSubmissions] = useState<FormSubmitSchema>({
        questions: [],
        submissions: [],
    });
    const [initialUserSubmissions, setInitialUserSubmissions] = useState<FormSubmitSchema>({
        questions: [],
        submissions: [],
    });
    const [assignmentTaskOutsideProvider, setAssignmentTaskOutsideProvider] = useState<any>(null);
    const [userSubmissionObject, setUserSubmissionObject] = useState<any>(null);
    // Hydrate the student's saved submission exactly once (see call site), so
    // later query refetches can't overwrite in-progress edits and stop auto-save.
    const submissionHydratedForRef = React.useRef<string | null>(null);
    const interactedRef = React.useRef(false);

    const handleUserAnswerChange = (questionUUID: string, blankUUID: string, answer: string) => {
        interactedRef.current = true;
        const updatedSubmissions = [...userSubmissions.submissions];
        const existingIndex = updatedSubmissions.findIndex(
            (submission) => submission.questionUUID === questionUUID && submission.blankUUID === blankUUID
        );

        if (existingIndex !== -1) {
            updatedSubmissions[existingIndex] = { ...updatedSubmissions[existingIndex], answer };
        } else {
            updatedSubmissions.push({
                questionUUID,
                blankUUID,
                answer,
            });
        }

        setUserSubmissions({
            ...userSubmissions,
            submissions: updatedSubmissions,
        });
    };

    const handleUserAnswerBlur = (questionUUID: string, blankUUID: string, answer: string) => {
        // Auto-focus next blank only when user leaves the current input and it has content
        if (answer.trim() && view === 'student') {
            const allBlanks = questions.flatMap(q => q.blanks.map(b => ({ questionUUID: q.questionUUID, blankUUID: b.blankUUID })));
            const currentIndex = allBlanks.findIndex(b => b.questionUUID === questionUUID && b.blankUUID === blankUUID);
            const nextBlank = allBlanks[currentIndex + 1];
            
            if (nextBlank) {
                setTimeout(() => {
                    const nextInput = document.querySelector(`[data-blank-id="${nextBlank.blankUUID}"]`) as HTMLInputElement;
                    if (nextInput && !nextInput.value.trim()) {
                        nextInput.focus();
                    }
                }, 100);
            }
        }
    };

    const submitFC = async (opts?: { silent?: boolean }) => {
        if (userSubmissions.submissions.length === 0) {
            if (!opts?.silent) toast.error(t('dashboard.assignments.editor.task_editor.form.fill_one_blank'));
            return false;
        }

        const values = {
            assignment_task_submission_uuid: userSubmissions.assignment_task_submission_uuid || null,
            task_submission: userSubmissions,
            grade: 0,
            task_submission_grade_feedback: '',
        };

        const res = await handleAssignmentTaskSubmission(
            values,
            assignmentTaskUUID,
            assignment.assignment_object.assignment_uuid,
            access_token
        );

        if (res.success) {
            if (!opts?.silent) toast.success(t('dashboard.assignments.editor.task_editor.form.submitted'));
            const savedUUID = res.data?.assignment_task_submission_uuid || userSubmissions.assignment_task_submission_uuid;
            // Baseline = exactly what we sent. Live = the LATEST answers (from
            // prev), never reverted to the call-time snapshot, so any edit made
            // during the save round-trip survives and re-triggers auto-save.
            setInitialUserSubmissions({ ...userSubmissions, assignment_task_submission_uuid: savedUUID });
            setUserSubmissions(prev => ({ ...prev, assignment_task_submission_uuid: savedUUID }));
            // Keep the shared batch task-submissions cache in step with what we
            // just persisted. It has a 60s staleTime, so without this a remount
            // re-hydrates the page-load snapshot and overwrites answers the
            // learner already saved. Patching (rather than invalidating) is what
            // makes this safe on the ~1s silent auto-save path.
            if (res.data) {
                queryClient.setQueryData(
                    queryKeys.assignments.taskSubmission(assignment.assignment_object.assignment_uuid),
                    (prev: any) => (prev ? { ...prev, [assignmentTaskUUID]: res.data } : prev)
                );
            }
            // Silent auto-saves skip the refetch (draft save; would re-hydrate).
            if (!opts?.silent) {
                queryClient.invalidateQueries({ queryKey: queryKeys.assignments.taskSubmission(assignment.assignment_object.assignment_uuid) });
            }
            return true;
        } else {
            console.error('Submission error:', res);
            if (!opts?.silent) toast.error(t('dashboard.assignments.editor.task_editor.form.submit_error'));
            return false;
        }
    };

    const gradeCustomFC = async (grade: number, feedback?: string) => {
        if (!user_id) {
            toast.error(t('dashboard.assignments.editor.grading.user_id_required'));
            return;
        }
        // There must be an existing submission row to grade. Without this guard
        // (the siblings already have it) the PUT falls through to an upsert on
        // the CALLER's own row (the instructor's), where the grade is silently
        // forced to 0 while the UI reports success, and the student's task stays
        // ungraded.
        if (!userSubmissions?.assignment_task_submission_uuid) {
            toast.error(t('dashboard.assignments.submissions.preview.not_submitted'));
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
    };

    const gradeFC = async () => {
        if (!user_id) {
            toast.error(t('dashboard.assignments.editor.grading.user_id_required'));
            return;
        }

        // Calculate grade based on correct answers
        let correctAnswers = 0;
        let totalBlanks = 0;

        questions.forEach((question) => {
            question.blanks.forEach((blank) => {
                // Mirror the server grader: a blank with no configured answer
                // can't be auto-scored, so it counts toward neither the
                // numerator nor the denominator. Counting it here inflated the
                // denominator and made this preview grade lower than the server's.
                const correct = (blank.correctAnswer ?? '').trim();
                if (!correct) return;
                totalBlanks++;
                const userAnswer = userSubmissions.submissions.find(
                    (submission) => submission.questionUUID === question.questionUUID && submission.blankUUID === blank.blankUUID
                );
                if (userAnswer && userAnswer.answer.toLowerCase().trim() === correct.toLowerCase()) {
                    correctAnswers++;
                }
            });
        });

        const maxPoints = assignmentTaskOutsideProvider?.max_grade_value || 100;
        const finalGrade = totalBlanks > 0 ? Math.round((correctAnswers / totalBlanks) * maxPoints) : 0;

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
            toast.success(t('dashboard.assignments.editor.task_editor.form.graded_success_detail', { grade: finalGrade, correct: correctAnswers, total: totalBlanks }));
        } else {
            toast.error(t('dashboard.assignments.editor.grading.graded_error'));
        }
    };

    async function getAssignmentTaskSubmissionFromIdentifiedUserUI() {
        if (!access_token || !user_id) {
            return;
        }
        
        if (assignmentTaskUUID) {
            const res = await getAssignmentTaskSubmissionsUser(assignmentTaskUUID, user_id, assignment.assignment_object.assignment_uuid, access_token);
            if (res.success) {
                // A learner who never answered this task has no submissions
                // array; keep the shape the render code relies on.
                const hydrated = {
                    ...res.data.task_submission,
                    submissions: Array.isArray(res.data.task_submission?.submissions) ? res.data.task_submission.submissions : [],
                    assignment_task_submission_uuid: res.data.assignment_task_submission_uuid
                };
                setUserSubmissions(hydrated);
                setInitialUserSubmissions(hydrated);
                setUserSubmissionObject(res.data);
            }
        }
    }

    useEffect(() => {
        // Used only by grading view; student view hydrates from useAssignments() context
        const loadAssignmentTask = async () => {
            if (assignmentTaskUUID) {
                const res = await getAssignmentTask(assignmentTaskUUID, access_token);
                if (res.success) {
                    setAssignmentTaskOutsideProvider(res.data);
                    if (res.data.contents?.questions && res.data.contents.questions.length > 0) {
                        setQuestions(res.data.contents.questions);
                    } else if (view !== 'teacher') {
                        setQuestions([]);
                    }
                }
            }
        };

        // Hydrate task data + user submission for the student view from the
        // already-fetched AssignmentContext + batch task-submissions map. No
        // per-task network calls.
        const hydrateStudentFromContext = () => {
            if (!assignmentTaskUUID) return;
            const task = assignment?.assignment_tasks?.find(
                (t: any) => t.assignment_task_uuid === assignmentTaskUUID
            );
            if (task) {
                setAssignmentTaskOutsideProvider(task);
                if (task.contents?.questions && task.contents.questions.length > 0) {
                    setQuestions(task.contents.questions);
                } else {
                    setQuestions([]);
                }
            }
            // Hydrate the saved submission once, when the batch first resolves.
            // Runs even if the learner already started answering: the baseline +
            // submission uuid are always adopted (so saves target the right row
            // and dirty detection works) while their live answers are preserved.
            if (taskSubmissionsMap !== null && submissionHydratedForRef.current !== assignmentTaskUUID) {
                const sub = taskSubmissionsMap?.[assignmentTaskUUID] ?? null;
                if (sub) {
                    // Deep-copy into two independent states so a later edit can't
                    // mutate the baseline through a shared submissions reference.
                    const clone = () => ({
                        ...sub.task_submission,
                        submissions: (sub.task_submission?.submissions ?? []).map((s: any) => ({ ...s })),
                        assignment_task_submission_uuid: sub.assignment_task_submission_uuid,
                    });
                    setInitialUserSubmissions(clone());
                    if (interactedRef.current) {
                        setUserSubmissions((prev: any) => ({
                            ...prev,
                            assignment_task_submission_uuid: sub.assignment_task_submission_uuid,
                        }));
                    } else {
                        setUserSubmissions(clone());
                    }
                }
                submissionHydratedForRef.current = assignmentTaskUUID;
            }
        };

        // Set assignment task UUID in context
        assignmentTaskStateHook({
            setSelectedAssignmentTaskUUID: assignmentTaskUUID,
        });

        // Teacher area - Load from context first, then from API if needed
        if (view === 'teacher') {
            if (assignmentTaskState.assignmentTask.contents?.questions) {
                setQuestions(assignmentTaskState.assignmentTask.contents.questions);
            } else {
                loadAssignmentTask();
            }
        }
        // Student area: zero per-task network calls.
        else if (view === 'student') {
            hydrateStudentFromContext();
        }
        // Grading area: per-task fetches are fine here (one task at a time).
        else if (view === 'grading') {
            loadAssignmentTask();
            getAssignmentTaskSubmissionFromIdentifiedUserUI();
        }
    }, [assignmentTaskState, assignment, assignmentTaskStateHook, access_token, assignmentTaskUUID, view, taskSubmissionsMap]);

    // Ensure questions is always an array for teacher view
    if (view === 'teacher' && (!questions || questions.length === 0)) {
        setQuestions([
            { 
                questionText: '', 
                questionUUID: 'question_' + uuidv4(), 
                blanks: [{ 
                    placeholder: t('dashboard.assignments.editor.task_editor.form.default_blank_placeholder'), 
                    correctAnswer: '', 
                    hint: '',
                    blankUUID: 'blank_' + uuidv4() 
                }] 
            },
        ]);
        return null; // Return null to prevent rendering while state updates
    }

    if (view === 'teacher' || (questions && questions.length > 0)) {
        return (
            <AssignmentBoxUI
                submitFC={submitFC}
                saveFC={saveFC}
                gradeFC={gradeFC}
                gradeCustomFC={gradeCustomFC}
                view={view}
                currentPoints={userSubmissionObject?.grade}
                currentFeedback={userSubmissionObject?.task_submission_grade_feedback}
                maxPoints={assignmentTaskOutsideProvider?.max_grade_value}
                dirtyValue={serializeBlankAnswers(userSubmissions.submissions)}
                savedValue={serializeBlankAnswers(initialUserSubmissions.submissions)}
                taskUUID={assignmentTaskUUID}
                type="form"
                autoGradable={true}
            >
                {view === 'grading' && (
                    <div className="mb-6 p-4 bg-gradient-to-r from-blue-50 to-indigo-50 rounded-lg border border-blue-200">
                        <h3 className="text-sm font-semibold text-gray-800 mb-2">{t('dashboard.assignments.editor.task_editor.form.summary_title')}</h3>
                        <div className="grid grid-cols-3 gap-4 text-sm">
                            <div className="text-center">
                                <div className="text-lg font-bold text-blue-600">
                                    {questions.flatMap(q => q.blanks).length}
                                </div>
                                <div className="text-gray-600">{t('dashboard.assignments.editor.task_editor.form.total_blanks')}</div>
                            </div>
                            <div className="text-center">
                                <div className="text-lg font-bold text-green-600">
                                    {questions.flatMap(q => q.blanks).filter(blank => {
                                        const userAnswer = userSubmissions.submissions.find(s => s.blankUUID === blank.blankUUID);
                                        return userAnswer && userAnswer.answer.toLowerCase().trim() === blank.correctAnswer.toLowerCase().trim();
                                    }).length}
                                </div>
                                <div className="text-gray-600">{t('dashboard.assignments.editor.task_editor.form.correct')}</div>
                            </div>
                            <div className="text-center">
                                <div className="text-lg font-bold text-red-600">
                                    {questions.flatMap(q => q.blanks).length - questions.flatMap(q => q.blanks).filter(blank => {
                                        const userAnswer = userSubmissions.submissions.find(s => s.blankUUID === blank.blankUUID);
                                        return userAnswer && userAnswer.answer.toLowerCase().trim() === blank.correctAnswer.toLowerCase().trim();
                                    }).length}
                                </div>
                                <div className="text-gray-600">{t('dashboard.assignments.editor.task_editor.form.incorrect')}</div>
                            </div>
                        </div>
                    </div>
                )}
                <div className="flex flex-col space-y-6">
                    {questions && questions.map((question, qIndex) => (
                        <div key={qIndex} className="flex flex-col space-y-1.5">
                            <div className="flex space-x-2 items-center">
                                {view === 'teacher' ? (
                                    <RichTextField text={question.questionText} className="w-full" textClassName="w-full px-3 text-neutral-600 bg-[#00008b00] border-2 border-gray-200 rounded-md border-dotted text-sm font-bold">
                                        <textarea
                                            value={question.questionText}
                                            onChange={(e) => handleQuestionChange(qIndex, e.target.value)}
                                            placeholder={t('dashboard.assignments.editor.task_editor.form.question_placeholder')}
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

                            {/* Blanks section */}
                            <div className="flex flex-col space-y-2">
                                {question.blanks.map((blank, bIndex) => view === 'student' ? (
                                    // Learner: a plain labelled field per blank.
                                    <div key={bIndex} className="flex flex-col gap-1.5">
                                        <input
                                            value={userSubmissions.submissions?.find(
                                                (submission) => submission.questionUUID === question.questionUUID && submission.blankUUID === blank.blankUUID
                                            )?.answer || ''}
                                            onChange={(e) => !answersLocked && handleUserAnswerChange(question.questionUUID!, blank.blankUUID!, e.target.value)}
                                            onBlur={(e) => !answersLocked && handleUserAnswerBlur(question.questionUUID!, blank.blankUUID!, e.target.value)}
                                            onPaste={handlePaste}
                                            readOnly={answersLocked}
                                            placeholder={blank.placeholder}
                                            aria-label={blank.placeholder || question.questionText}
                                            data-blank-id={blank.blankUUID}
                                            className={answerInputClass}
                                        />
                                        {/* Nothing at all when this blank's key was withheld:
                                            an empty "Expected answer:" is worse than nothing. */}
                                        {revealAnswerKey && typeof blank.correctAnswer === 'string' && (
                                            <span className="inline-flex w-fit items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs text-emerald-700">
                                                <Check size={11} />
                                                <span className="font-semibold">{t('assignments.form.expected_answer')}:</span>
                                                <span>{blank.correctAnswer}</span>
                                            </span>
                                        )}
                                        {blank.hint && (
                                            <p className="text-xs text-sky-700">💡 <RichText text={blank.hint} /></p>
                                        )}
                                    </div>
                                ) : (
                                    <div key={bIndex} className="flex">
                                        <div className="blank-item outline-3 outline-white pe-2 shadow-sm w-full flex items-center space-x-2 min-h-[40px] hover:bg-opacity-100 hover:shadow-md rounded-lg bg-white text-sm duration-150 ease-linear nice-shadow">
                                            <div className="font-bold text-base flex flex-none items-center justify-center self-stretch w-[40px] rounded-s-md text-slate-800 bg-slate-100/80">
                                                <TextT size={14} />
                                            </div>
                                            {view === 'teacher' ? (
                                                <div className="flex flex-col space-y-1 w-full py-2">
                                                    <input
                                                        value={blank.placeholder}
                                                        onChange={(e) => handleBlankChange(qIndex, bIndex, 'placeholder', e.target.value)}
                                                        placeholder={t('dashboard.assignments.editor.task_editor.form.blank_placeholder')}
                                                        className="w-full mx-2 px-3 pe-6 text-neutral-600 bg-[#00008b00] border-2 border-gray-200 rounded-md border-dotted text-sm font-bold"
                                                    />
                                                    <input
                                                        value={blank.correctAnswer}
                                                        onChange={(e) => handleBlankChange(qIndex, bIndex, 'correctAnswer', e.target.value)}
                                                        placeholder={t('dashboard.assignments.editor.task_editor.form.correct_answer')}
                                                        className="w-full mx-2 px-3 pe-6 text-neutral-600 bg-lime-50 border-2 border-lime-200 rounded-md border-dotted text-sm font-bold"
                                                    />
                                                    <input
                                                        value={blank.hint || ''}
                                                        onChange={(e) => handleBlankChange(qIndex, bIndex, 'hint', e.target.value)}
                                                        placeholder={t('dashboard.assignments.editor.task_editor.general.hint_optional')}
                                                        className="w-full mx-2 px-3 pe-6 text-neutral-600 bg-blue-50 border-2 border-blue-200 rounded-md border-dotted text-xs"
                                                    />
                                                </div>
                                            ) : view === 'grading' ? (
                                                <div className="flex flex-col space-y-1 w-full py-2">
                                                    <div className="flex items-center space-x-2 w-full mx-2">
                                                        <input
                                                            value={userSubmissions.submissions.find(
                                                                (submission) => submission.questionUUID === question.questionUUID && submission.blankUUID === blank.blankUUID
                                                            )?.answer || ''}
                                                            readOnly
                                                            className="flex-1 px-3 pe-6 text-neutral-600 bg-gray-50 border-2 border-gray-200 rounded-md text-sm font-bold"
                                                        />
                                                    </div>
                                                    <div className="mx-2 text-xs text-gray-600">
                                                        <span className="font-semibold">{t('dashboard.assignments.editor.task_editor.form.expected')}</span> {blank.correctAnswer}
                                                    </div>
                                                    {blank.hint && (
                                                        <div className="mx-2 text-xs text-blue-600 italic">💡 <RichText text={blank.hint} /></div>
                                                    )}
                                                </div>
                                            ) : (
                                                <div className="flex flex-col space-y-1 w-full py-2">
                                                    <input
                                                        value={userSubmissions.submissions?.find(
                                                            (submission) => submission.questionUUID === question.questionUUID && submission.blankUUID === blank.blankUUID
                                                        )?.answer || ''}
                                                        onChange={(e) => !submissionIsGraded && handleUserAnswerChange(question.questionUUID!, blank.blankUUID!, e.target.value)}
                                                        onBlur={(e) => !submissionIsGraded && handleUserAnswerBlur(question.questionUUID!, blank.blankUUID!, e.target.value)}
                                                        onPaste={handlePaste}
                                                        readOnly={submissionIsGraded}
                                                        placeholder={blank.placeholder}
                                                        data-blank-id={blank.blankUUID}
                                                        className="w-full mx-2 px-3 pe-6 py-2 md:py-0 text-neutral-600 bg-[#00008b00] border-2 border-gray-200 rounded-md focus:border-blue-400 focus:ring-2 focus:ring-blue-200 text-sm font-bold transition-all"
                                                    />
                                                    {/* Render nothing at all when this blank's key
                                                        was withheld; the learner still sees their
                                                        own answer and their score. An empty
                                                        "Expected answer:" is worse than nothing.
                                                        Checked per blank too, so a partially
                                                        stripped payload can't leak a blank chip. */}
                                                    {revealAnswerKey && typeof blank.correctAnswer === 'string' && (
                                                        <div className="mx-2 text-xs text-emerald-700 bg-emerald-50 px-2 py-1 rounded-md inline-flex items-center space-x-1 w-fit">
                                                            <Check size={11} />
                                                            <span className="font-semibold">{t('assignments.form.expected_answer')}:</span>
                                                            <span>{blank.correctAnswer}</span>
                                                        </div>
                                                    )}
                                                    {blank.hint && (
                                                        <div className="mx-2 text-xs text-blue-600 italic">💡 <RichText text={blank.hint} /></div>
                                                    )}
                                                </div>
                                            )}
                                            {view === 'teacher' && (
                                                <div
                                                    className="w-[20px] flex-none flex items-center h-[20px] rounded-lg bg-slate-200/60 text-slate-500 hover:bg-slate-300 text-sm transition-all ease-linear cursor-pointer"
                                                    onClick={() => removeBlank(qIndex, bIndex)}
                                                >
                                                    <Minus size={12} className="mx-auto" />
                                                </div>
                                            )}
                                            {view === 'grading' && (
                                                <div className={`w-fit flex-none flex text-xs px-2 py-0.5 space-x-1 items-center h-fit rounded-lg ${
                                                    userSubmissions.submissions.find(
                                                        (submission) => submission.questionUUID === question.questionUUID && submission.blankUUID === blank.blankUUID
                                                    )?.answer?.toLowerCase().trim() === blank.correctAnswer.toLowerCase().trim()
                                                        ? 'bg-lime-200 text-lime-600'
                                                        : 'bg-rose-200/60 text-rose-500'
                                                } text-sm`}>
                                                    {userSubmissions.submissions.find(
                                                        (submission) => submission.questionUUID === question.questionUUID && submission.blankUUID === blank.blankUUID
                                                    )?.answer?.toLowerCase().trim() === blank.correctAnswer.toLowerCase().trim() ? (
                                                        <>
                                                            <Check size={12} className="mx-auto" />
                                                            <p className="mx-auto font-bold text-xs">{t('dashboard.assignments.editor.task_editor.form.correct')}</p>
                                                        </>
                                                    ) : (
                                                        <>
                                                            <X size={12} className="mx-auto" />
                                                            <p className="mx-auto font-bold text-xs">{t('dashboard.assignments.editor.task_editor.form.incorrect')}</p>
                                                        </>
                                                    )}
                                                </div>
                                            )}
                                        </div>
                                        {view === 'teacher' && bIndex === question.blanks.length - 1 && question.blanks.length <= 4 && (
                                            <div className="flex justify-center mx-auto px-2">
                                                <div
                                                    className="outline-3 outline-white px-2 shadow-sm w-full flex items-center h-[40px] hover:bg-opacity-100 hover:shadow-md rounded-lg bg-white duration-150 cursor-pointer ease-linear nice-shadow"
                                                    onClick={() => addBlank(qIndex)}
                                                >
                                                    <Plus size={14} className="inline-block" />
                                                    <span></span>
                                                </div>
                                            </div>
                                        )}
                                    </div>
                                ))}
                            </div>
                        </div>
                    ))}
                </div>
                {view === 'teacher' && questions.length <= 5 && (
                    <div className="flex justify-center mx-auto px-2">
                        <div
                            className="flex w-full my-2 py-2 px-4 bg-white text-slate text-xs rounded-md nice-shadow hover:shadow-xs cursor-pointer space-x-3 items-center transition duration-150 ease-linear"
                            onClick={addQuestion}
                        >
                            <PlusCircle size={14} className="inline-block" />
                            <span>{t('dashboard.assignments.editor.task_editor.form.add_question')}</span>
                        </div>
                    </div>
                )}
            </AssignmentBoxUI>
        );
    }

    return (
        <div className='flex flex-row space-x-2 text-sm items-center'>
            <Info size={12} />
            <p>{t('dashboard.assignments.editor.task_editor.quiz.no_questions')}</p>
        </div>
    );
}

export default TaskFormObject; 