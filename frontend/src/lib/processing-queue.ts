import PQueue from 'p-queue';
import { writable } from 'svelte/store';
import { getApiUrl } from './api';
import { RouteName } from './generated/routes';
import type { SupabaseClient } from '@supabase/supabase-js';

// Define processing step types
export type ProcessingStep =
  | 'text_extraction'
  | 'translation'
  | 'wordforms'
  | 'phrases'
  | 'lemma_metadata';

// Define a step with its API endpoint and parameters
export interface QueuedStep {
  type: ProcessingStep;
  apiEndpoint: string;
  params: Record<string, any>;
  description: string;
  lemma?: string; // Optional: for lemma_metadata steps
}

// Define the shape of the status object from the API
interface SourcefileStatus {
  has_text: boolean;
  has_translation: boolean;
  wordforms_count: number;
  phrases_count: number;
  incomplete_lemmas: Array<{
    lemma: string;
    part_of_speech?: string;
    translations?: string[];
  }>;
  incomplete_lemmas_count: number;
}

export interface FailedWord {
  word: string;
  reason: string;
}

// `stop` means that going on to the next word is pointless: logged out, or the page has gone
type StepResult = { ok: true } | { ok: false; reason: string; stop: boolean };

// An error whose message was written for the reader
class StepError extends Error {}

// Stop after this many words in a row have failed: the rest would probably fail too
const MAX_FAILED_WORDS_IN_A_ROW = 3;

// Monotonically increasing run ID to prevent stale updates from old runs
let nextRunId = 1;

// Helper to create a unique key for a sourcefile
export function getSourcefileKey(target_language_code: string, sourcedir_slug: string, sourcefile_slug: string): string {
  return `${target_language_code}/${sourcedir_slug}/${sourcefile_slug}`;
}

// Create a store for tracking progress
export const processingState = writable({
  isProcessing: false,
  currentStep: null as ProcessingStep | null,
  progress: 0,
  totalSteps: 0,
  error: null as string | null,
  description: '',
  failedWords: [] as FailedWord[],
  untriedWords: 0, // Words we didn't get to, because too many in a row failed
  currentIteration: 0,
  totalIterations: 1,
  processedSourcefileData: null as any, // Will contain the updated sourcefile data after processing
  runId: 0, // Current run ID - used to prevent stale updates
  sourcefileKey: '' // Key to identify which sourcefile this state belongs to
});

// Default timeout for API requests (in ms)
const DEFAULT_REQUEST_TIMEOUT = 60000; // 60 seconds for most steps
const EXTRACTION_REQUEST_TIMEOUT = 120000; // 120 seconds for text extraction (can be slow)

export class SourcefileProcessingQueue {
  private queue: PQueue;
  private sourcefileData: {
    target_language_code: string;
    sourcedir_slug: string;
    sourcefile_slug: string;
  };
  private sourcefileType: 'text' | 'image' | 'audio'; // Track sourcefile type
  private supabaseClient: SupabaseClient | null; // Store the client instance
  private abortController: AbortController | null = null; // For cancelling in-flight requests
  private aborted = false; // The reader left the page

  constructor(
    supabaseClient: SupabaseClient | null, // Accept client instance
    target_language_code: string,
    sourcedir_slug: string,
    sourcefile_slug: string,
    sourcefile_type: 'text' | 'image' | 'audio' // Pass type during construction
  ) {
    // Default concurrency 1 to preserve step ordering; can be tuned later
    this.queue = new PQueue({ concurrency: 1 });
    this.supabaseClient = supabaseClient; // Store the passed client
    this.sourcefileData = {
      target_language_code,
      sourcedir_slug,
      sourcefile_slug
    };
    this.sourcefileType = sourcefile_type;
  }

  // Abort any in-flight requests for this queue
  public abort(): void {
    this.aborted = true;
    if (this.abortController) {
      this.abortController.abort();
      this.abortController = null;
      if (import.meta.env.DEV) console.log('Processing aborted');
    }
  }

  // Helper to make a fetch request with timeout and external abort signal
  private async fetchWithTimeout(
    url: string,
    options: RequestInit,
    timeoutMs: number
  ): Promise<Response> {
    // Create a new abort controller for this request
    const controller = new AbortController();
    
    // Store the controller so abort() can cancel it
    this.abortController = controller;
    
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    
    try {
      const response = await fetch(url, {
        ...options,
        signal: controller.signal
      });
      return response;
    } finally {
      clearTimeout(timeoutId);
      // Only clear if this is still the active controller
      if (this.abortController === controller) {
        this.abortController = null;
      }
    }
  }

  // Helper to safely update processing state only if this run is still current
  private updateStateIfCurrent(
    runId: number,
    updater: (state: typeof processingState extends import('svelte/store').Writable<infer T> ? T : never) => typeof processingState extends import('svelte/store').Writable<infer T> ? T : never
  ): boolean {
    let updated = false;
    processingState.update(state => {
      if (state.runId !== runId) {
        // This run is stale, don't update
        if (import.meta.env.DEV) console.log(`Skipping state update for stale run ${runId} (current: ${state.runId})`);
        return state;
      }
      updated = true;
      return updater(state);
    });
    return updated;
  }

  // Fetch the current status of the sourcefile
  private async fetchSourcefileStatus(): Promise<SourcefileStatus | null> {
    try {
      const response = await this.fetchWithTimeout(
        getApiUrl(
          RouteName.SOURCEFILE_PROCESSING_API_SOURCEFILE_STATUS_API,
          this.sourcefileData
        ),
        {
          method: 'GET',
          headers: { 'Content-Type': 'application/json' },
          cache: 'no-cache' // Ensure fresh status
        },
        DEFAULT_REQUEST_TIMEOUT
      );

      if (!response.ok) {
        console.error('Failed to fetch sourcefile status:', response.status);
        return null;
      }

      const data = await response.json();
      return data.status as SourcefileStatus;
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') {
        console.error('Status fetch timed out or was aborted');
      } else {
        console.error('Error fetching sourcefile status:', error);
      }
      return null;
    }
  }

  // Determine the necessary steps based on the current status
  private async determineSteps(status: SourcefileStatus | null): Promise<QueuedStep[]> {
    const steps: QueuedStep[] = [];
    if (!status) {
      console.error("Cannot determine steps without sourcefile status.");
      return []; // Cannot proceed without status
    }

    if (import.meta.env.DEV) console.log('Determining steps based on status:', status);

    // Determine if text extraction is needed
    const needsTextExtraction = (this.sourcefileType === 'image' || this.sourcefileType === 'audio') && !status.has_text;

    // 1. Add text extraction step if needed
    if (needsTextExtraction) {
      if (import.meta.env.DEV) console.log('Adding text extraction step.');
      steps.push({
        type: 'text_extraction',
        apiEndpoint: getApiUrl(
          RouteName.SOURCEFILE_PROCESSING_API_EXTRACT_TEXT_API,
          this.sourcefileData
        ),
        params: {},
        description: 'Extracting text'
      });
    }

    // Determine if text will be available (either already exists or will be extracted)
    const willHaveText = status.has_text || needsTextExtraction;

    // 2. Translation (if needed and text exists or will exist)
    if (willHaveText && !status.has_translation) {
      if (import.meta.env.DEV) console.log('Adding translation step.');
      steps.push({
        type: 'translation',
        apiEndpoint: getApiUrl(
          RouteName.SOURCEFILE_PROCESSING_API_TRANSLATE_API,
          this.sourcefileData
        ),
        params: {},
        description: 'Translating text'
      });
    }

    // 3. Wordforms & Phrases (if text exists or will exist)
    if (willHaveText) {
      if (import.meta.env.DEV) console.log('Adding wordforms extraction step.');
      steps.push({
        type: 'wordforms',
        apiEndpoint: getApiUrl(
          RouteName.SOURCEFILE_PROCESSING_API_PROCESS_WORDFORMS_API,
          this.sourcefileData
        ),
        params: {}, // Consider adding max_new_words if needed per iteration
        description: 'Extracting vocabulary'
      });

      if (import.meta.env.DEV) console.log('Adding phrases extraction step.');
      steps.push({
        type: 'phrases',
        apiEndpoint: getApiUrl(
          RouteName.SOURCEFILE_PROCESSING_API_PROCESS_PHRASES_API,
          this.sourcefileData
        ),
        params: {}, // Consider adding max_new_phrases if needed per iteration
        description: 'Extracting phrases'
      });
    }

    // 4. Lemma Metadata Completion (if text exists or will exist and there are incomplete lemmas)
    if (willHaveText && status.incomplete_lemmas_count > 0) {
      if (import.meta.env.DEV) console.log(`Adding ${status.incomplete_lemmas_count} lemma metadata completion steps.`);
      for (const lemmaInfo of status.incomplete_lemmas) {
        steps.push({
          type: 'lemma_metadata',
          apiEndpoint: getApiUrl(
            RouteName.LEMMA_API_COMPLETE_LEMMA_METADATA_API,
            {
              target_language_code: this.sourcefileData.target_language_code,
              lemma: lemmaInfo.lemma // Pass lemma identifier
            }
          ),
          params: {},
          description: `Completing metadata for "${lemmaInfo.lemma}"`,
          lemma: lemmaInfo.lemma // Store lemma for potential detailed logging/UI
        });
      }
    }

    return steps;
  }


  private wordFailureReason(error: unknown): string {
    if (error instanceof StepError) return error.message;
    if (error instanceof Error && error.name === 'AbortError') return 'It took too long.';
    return "Hello Zenno couldn't be reached, or its answer couldn't be read.";
  }

  // Process a single step. A failed word is left to the caller; any other failure ends the run.
  private async processSingleStep(step: QueuedStep, runId: number): Promise<StepResult> {
     if (import.meta.env.DEV) console.log(`Processing step: ${step.type}`, { apiEndpoint: step.apiEndpoint, params: step.params });

     // Update state only if this run is still current
     if (!this.updateStateIfCurrent(runId, state => ({
      ...state,
      isProcessing: true,
      currentStep: step.type,
      description: step.description,
      error: null,
    }))) {
      // Run is stale, abort this step
      return { ok: false, reason: '', stop: true };
    }

    let needsLogin = false;
    try {
      if (import.meta.env.DEV) console.log(`Sending ${step.type} request to ${step.apiEndpoint}`);
      
      // Use the stored supabaseClient instance
      const headers: HeadersInit = { 'Content-Type': 'application/json' };
      let accessToken: string | null = null;
      
      if (this.supabaseClient) {
        try {
          const { data } = await this.supabaseClient.auth.getSession();
          accessToken = data?.session?.access_token ?? null;
          if (import.meta.env.DEV) console.log('Got access token:', accessToken ? 'Yes (token available)' : 'No (null token)');
        } catch (error) {
          console.error('Error getting Supabase session:', error);
        }
      } else {
        console.warn('No Supabase client available for authentication');
      }
      
      if (accessToken) {
        headers['Authorization'] = `Bearer ${accessToken}`;
        if (import.meta.env.DEV) console.log('Added Authorization header with Bearer token');
      } else {
        console.warn('No access token available, request will be unauthenticated');
      }

      if (this.aborted) return { ok: false, reason: '', stop: true };

      // Use longer timeout for text extraction (OCR/transcription can be slow)
      const timeout = step.type === 'text_extraction' 
        ? EXTRACTION_REQUEST_TIMEOUT 
        : DEFAULT_REQUEST_TIMEOUT;

      const response = await this.fetchWithTimeout(
        step.apiEndpoint, 
        {
          method: 'POST', 
          headers: headers,
          body: JSON.stringify(step.params),
        },
        timeout
      );

      if (import.meta.env.DEV) console.log(`${step.type} response status:`, response.status);

      if (!response.ok) {
        let errorData: { error: string; reason?: string } = { error: `HTTP error ${response.status}` };
        try {
          errorData = await response.json();
        } catch (e) { /* Ignore JSON parsing error */ }

        console.error(`Error in ${step.type} response:`, errorData);

        if (response.status === 401) {
          needsLogin = true;
          console.error('Unauthorized error response:', errorData);
          const loginUrl = `/auth?next=${encodeURIComponent(window.location.pathname)}`;
          const errorMsg = 'Unauthorized. You may need to log in again.';
          
          // Provide a clearer error message with a login link
          throw new StepError(`${errorMsg} Please <a href="${loginUrl}">log in</a> to process this file.`);
        }

        // Handle duplicate key errors gracefully (as warnings)
        if (errorData.error &&
            (errorData.error.includes("duplicate key value") ||
             errorData.error.includes("violates unique constraint"))) {
          console.warn(`Duplicate entry detected during ${step.type} processing:`, errorData.error);
          // Treat as success to allow queue to continue for other steps
          this.updateStateIfCurrent(runId, state => ({ ...state, progress: state.progress + 1 }));
          return { ok: true };
        } else {
          throw new StepError(
            step.lemma
              ? errorData.reason || "The server couldn't complete it."
              : errorData.error || `Failed to process ${step.type}`
          );
        }
      } else {
        const responseData = await response.json();
        if (import.meta.env.DEV) console.log(`${step.type} response data:`, responseData);
        this.updateStateIfCurrent(runId, state => ({ ...state, progress: state.progress + 1 }));
        return { ok: true }; // Step succeeded
      }
    } catch (error) {
      // Handle timeout/abort differently from other errors
      const isAbort = error instanceof Error && error.name === 'AbortError';
      const errorMessage = isAbort 
        ? `Request timed out for ${step.type}. Please try again.`
        : (error instanceof Error ? error.message : 'Unknown error');
      
      console.error(`Error processing ${step.type}:`, error);

      if (step.lemma && !needsLogin && !this.aborted) {
        return { ok: false, reason: this.wordFailureReason(error), stop: false };
      }

      this.updateStateIfCurrent(runId, state => ({
        ...state,
        error: this.aborted ? null : errorMessage,
        isProcessing: false, // Stop processing on error
      }));
      return { ok: false, reason: errorMessage, stop: true };
    }
  }


  private endQuietly(runId: number): false {
    this.updateStateIfCurrent(runId, state => ({ ...state, isProcessing: false, error: null }));
    return false;
  }

  // Start processing for a given number of iterations
  public async processAll(iterations: number = 1): Promise<boolean> {
    if (this.aborted) return false;

    // Assign a new run ID to prevent stale updates from previous runs
    const runId = nextRunId++;
    
    // Create the sourcefile key for this processing run
    const sourcefileKey = getSourcefileKey(
      this.sourcefileData.target_language_code,
      this.sourcefileData.sourcedir_slug,
      this.sourcefileData.sourcefile_slug
    );
    
    processingState.update(state => ({
      ...state,
      isProcessing: true,
      currentStep: null, // Reset current step from previous run
      description: 'Starting...', // Reset description from previous run
      progress: 0,
      totalSteps: 0, // Will be updated per iteration
      error: null,
      currentIteration: 0,
      totalIterations: iterations,
      processedSourcefileData: null,
      failedWords: [],
      untriedWords: 0,
      runId: runId, // Store current run ID
      sourcefileKey: sourcefileKey // Store which sourcefile this is for
    }));

    let overallSuccess = true;

    // 1. Fetch current status to determine required steps
    const currentStatus = await this.fetchSourcefileStatus();
    if (!currentStatus) {
      console.error(`Failed to fetch status, aborting.`);
      this.updateStateIfCurrent(runId, state => ({
        ...state,
        error: this.aborted ? null : "Failed to fetch sourcefile status",
        isProcessing: false
      }));
      return false;
    }

    // 2. Determine all steps needed based on current status
    const allSteps = await this.determineSteps(currentStatus);
    if (allSteps.length === 0) {
      if (import.meta.env.DEV) console.log('No processing steps needed.');
      this.updateStateIfCurrent(runId, state => ({
        ...state,
        isProcessing: false,
        description: 'No processing needed'
      }));
      return true;
    }

    // 3. Separate normal steps from lemma metadata steps
    // Normal steps will be run first; lemma metadata will be fetched fresh after normal steps complete
    const normalSteps: QueuedStep[] = [];

    // Only keep non-lemma-metadata steps for now
    allSteps.forEach(step => {
      if (step.type !== 'lemma_metadata') {
        normalSteps.push(step);
      }
    });

    // Calculate total steps for progress bar (lemma metadata will be added after normal steps)
    // For now, estimate with initial lemma count - will be updated after normal steps
    const initialLemmaCount = currentStatus.incomplete_lemmas_count;
    let totalStepsCount = (normalSteps.length * iterations) + initialLemmaCount;
    if (import.meta.env.DEV) console.log(`Processing ${normalSteps.length} normal steps × ${iterations} iterations + ~${initialLemmaCount} lemma metadata steps`);

    this.updateStateIfCurrent(runId, state => ({
      ...state,
      totalSteps: totalStepsCount,
      progress: 0 // Reset progress counter
    }));

    // Build queue with desired order and preserve sequential execution.
    // Create a new queue for this run and keep a local reference to avoid
    // issues if processAll() is called again while this run is in progress.
    const runQueue = new PQueue({ concurrency: 1 });

    // Track iteration UI state; must be declared before scheduling tasks
    let currentStepIndex = 1;
    let currentIterationTracking = 1;
    const stepsInCurrentIteration = normalSteps.length;
    let aborted = false;

    // 4. Process normal steps for each iteration
    for (let i = 0; i < iterations; i++) {
      const currentIteration = i + 1;
      if (import.meta.env.DEV) console.log(`--- Queueing normal steps for iteration ${currentIteration}/${iterations} ---`);
      
      // Add all normal steps to the queue as scheduled tasks
      for (const step of normalSteps) {
        const stepCopy = { ...step } as QueuedStep;
        runQueue.add(async () => {
          if (aborted) {
            return;
          }
          // Update iteration counter for the UI prior to running the task
          if (stepCopy.type !== 'lemma_metadata') {
            if (currentStepIndex > stepsInCurrentIteration) {
              currentIterationTracking++;
              currentStepIndex = 1;
            } else {
              currentStepIndex++;
            }
            this.updateStateIfCurrent(runId, state => ({ 
              ...state, 
              currentIteration: currentIterationTracking 
            }));
          }
          const result = await this.processSingleStep(stepCopy, runId);
          if (!result.ok) {
            overallSuccess = false;
            aborted = true;
            return;
          }
          return;
        });
      }
    }

    // 5. Wait for normal steps to complete
    await runQueue.onIdle();
    
    if (this.aborted) return this.endQuietly(runId);

    // 6. If not aborted, re-fetch status and process lemma metadata with fresh data
    if (!aborted) {
      if (import.meta.env.DEV) console.log('Normal steps complete. Re-fetching status for fresh lemma metadata...');
      const freshStatus = await this.fetchSourcefileStatus();
      
      // Handle status fetch failure - log warning but allow partial success
      // The main processing (text extraction, translation, etc.) may have succeeded
      if (!freshStatus) {
        console.warn('Failed to fetch fresh status for lemma metadata - continuing with partial results');
        overallSuccess = false; // Mark as partial failure but continue to final data fetch
        this.updateStateIfCurrent(runId, state => ({
          ...state,
          error: "We couldn't get the list of words to complete. Please try again."
        }));
      }
      
      if (freshStatus && freshStatus.incomplete_lemmas_count > 0) {
        // Update total steps count with actual lemma count
        const normalStepsCompleted = normalSteps.length * iterations;
        totalStepsCount = normalStepsCompleted + freshStatus.incomplete_lemmas_count;
        
        this.updateStateIfCurrent(runId, state => ({
          ...state,
          totalSteps: totalStepsCount
        }));
        
        if (import.meta.env.DEV) console.log(`--- Processing ${freshStatus.incomplete_lemmas_count} lemma metadata steps (fresh) ---`);
        
        const failedWords: FailedWord[] = [];
        let failedInARow = 0;
        const words = freshStatus.incomplete_lemmas;

        for (const [i, { lemma }] of words.entries()) {
          const step: QueuedStep = {
            type: 'lemma_metadata',
            apiEndpoint: getApiUrl(RouteName.LEMMA_API_COMPLETE_LEMMA_METADATA_API, {
              target_language_code: this.sourcefileData.target_language_code,
              lemma
            }),
            params: {},
            description: `Completing metadata for "${lemma}"`,
            lemma
          };
          this.updateStateIfCurrent(runId, state => ({ ...state, currentIteration: iterations }));

          const result = await this.processSingleStep(step, runId);
          if (result.ok) {
            failedInARow = 0;
            continue;
          }
          overallSuccess = false;
          if (result.stop) break;

          failedWords.push({ word: lemma, reason: result.reason });
          failedInARow++;
          const giveUp = failedInARow >= MAX_FAILED_WORDS_IN_A_ROW;
          this.updateStateIfCurrent(runId, state => ({
            ...state,
            progress: state.progress + 1,
            failedWords: [...failedWords],
            untriedWords: giveUp ? words.length - i - 1 : 0
          }));
          if (giveUp) break;
        }
      } else if (freshStatus) {
        // freshStatus exists but has no incomplete lemmas
        if (import.meta.env.DEV) console.log('No incomplete lemmas to process.');
        // Update totalSteps to match actual count (no lemma steps)
        const normalStepsCompleted = normalSteps.length * iterations;
        this.updateStateIfCurrent(runId, state => ({
          ...state,
          totalSteps: normalStepsCompleted
        }));
      }
      // If freshStatus is null, we already logged warning above
    }

    if (this.aborted) return this.endQuietly(runId);

    // Final state update - only if this run is still current
    if (import.meta.env.DEV) console.log('Processing finished. Fetching final data...');
    try {
      const finalSourcefileData = await this.getFullSourcefileData(); // Fetch final state for UI update
      // Otherwise this text would replace the one on the page the reader has gone to
      if (this.aborted) return this.endQuietly(runId);
      this.updateStateIfCurrent(runId, state => ({
        ...state,
        isProcessing: false, // Processing is complete (or stopped due to error)
        currentStep: null,
         // Ensure progress reflects completion if successful
        progress: overallSuccess ? state.totalSteps : state.progress,
        processedSourcefileData: finalSourcefileData,
        description: overallSuccess
          ? 'Processing complete!'
          : state.failedWords.length > 0
            ? 'Processing finished, but some words failed.'
            : 'Processing failed.',
      }));
    } catch (error) {
      if (this.aborted) return this.endQuietly(runId);
      console.error('Error fetching final sourcefile data:', error);
      this.updateStateIfCurrent(runId, state => ({
        ...state,
        isProcessing: false,
        currentStep: null,
        error: state.error || "Failed to fetch final sourcefile data",
        processedSourcefileData: null,
        description: 'Processing finished with errors.',
      }));
      overallSuccess = false;
    }

    if (import.meta.env.DEV) console.log(`Overall processing success: ${overallSuccess}`);
    return overallSuccess;
  }

  // Get the full sourcefile data including recognized words for updating the UI
  // Throws on failure instead of returning error object, so caller can handle properly
  private async getFullSourcefileData(): Promise<any> {
    // Fetch the complete sourcefile text data to get updated recognized words
    const response = await this.fetchWithTimeout(
      getApiUrl(
        RouteName.SOURCEFILE_API_INSPECT_SOURCEFILE_TEXT_API,
        this.sourcefileData
      ),
      {
        method: 'GET',
        headers: { 'Content-Type': 'application/json' },
        cache: 'no-cache' // Ensure fresh data
      },
      DEFAULT_REQUEST_TIMEOUT
    );

    if (!response.ok) {
      throw new Error(`Failed to get complete sourcefile data (status: ${response.status})`);
    }

    return await response.json();
  }
}