import { useEffect, useRef, useState } from 'react';

type SpeechAlternativeLike = { transcript: string };
type SpeechResultLike = ArrayLike<SpeechAlternativeLike> & { isFinal: boolean };
type SpeechResultEventLike = Event & { resultIndex: number; results: ArrayLike<SpeechResultLike> };
type SpeechErrorEventLike = Event & { error: string };

interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  maxAlternatives: number;
  onresult: ((event: SpeechResultEventLike) => void) | null;
  onerror: ((event: SpeechErrorEventLike) => void) | null;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

type SpeechRecognitionWindow = Window & {
  SpeechRecognition?: new () => SpeechRecognitionLike;
  webkitSpeechRecognition?: new () => SpeechRecognitionLike;
};

type VoiceInputProps = {
  disabled?: boolean;
  onChange: (value: string) => void;
  onRecordingChange: (recording: boolean) => void;
  value: string;
};

function browserLanguage(): string {
  const language = navigator.language || 'en-US';
  return language.toLowerCase().startsWith('vi') ? 'vi-VN' : language;
}

function messageForSpeechError(code: string): string {
  switch (code) {
    case 'not-allowed':
    case 'service-not-allowed':
      return 'Microphone or speech recognition permission was denied. Check browser permissions and try again.';
    case 'audio-capture':
      return 'No microphone was found. Connect or enable a microphone, then try again.';
    case 'network':
      return 'The browser speech service could not connect. Check your connection or type the review instead.';
    case 'no-speech':
      return 'No speech was detected. Try again and speak after the microphone starts.';
    default:
      return 'Voice input stopped unexpectedly. You can retry or type the review.';
  }
}

export default function VoiceInput({ disabled = false, onChange, onRecordingChange, value }: VoiceInputProps) {
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const recordingRef = useRef(false);
  const baseTextRef = useRef('');
  const capturedTextRef = useRef('');
  const failedRef = useRef(false);
  const silenceTimerRef = useRef<number | null>(null);
  const [recording, setRecording] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [language, setLanguage] = useState<'auto' | 'en-US' | 'vi-VN'>('auto');

  function setRecordingState(next: boolean) {
    recordingRef.current = next;
    setRecording(next);
    onRecordingChange(next);
  }

  useEffect(() => () => {
    recordingRef.current = false;
    if (silenceTimerRef.current !== null) window.clearTimeout(silenceTimerRef.current);
    const recognition = recognitionRef.current;
    if (recognition) {
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.onstart = null;
      recognition.onend = null;
      recognition.abort();
    }
    recognitionRef.current = null;
  }, []);

  function startRecording() {
    setError('');
    setStatus('');

    const recognitionApi = window as SpeechRecognitionWindow;
    const Recognition = recognitionApi.SpeechRecognition || recognitionApi.webkitSpeechRecognition;
    if (!Recognition) {
      setError('Voice typing is not supported in this browser. Try Chrome or Edge, or type the review.');
      return;
    }
    if (!window.isSecureContext) {
      setError('Voice typing requires a secure page. Use HTTPS or localhost.');
      return;
    }

    const recognition = new Recognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    recognition.lang = language === 'auto' ? browserLanguage() : language;
    recognitionRef.current = recognition;
    baseTextRef.current = value.trim();
    capturedTextRef.current = '';
    failedRef.current = false;

    recognition.onstart = () => {
      setRecordingState(true);
      setStatus(`Listening in ${recognition.lang}. Auto-stops after about 3 seconds of silence, or press Stop.`);
    };
    recognition.onresult = (event) => {
      if (!recordingRef.current) return;
      const finalParts: string[] = [];
      const interimParts: string[] = [];
      for (let index = 0; index < event.results.length; index += 1) {
        const phrase = event.results[index][0]?.transcript?.trim();
        if (!phrase) continue;
        (event.results[index].isFinal ? finalParts : interimParts).push(phrase);
      }
      const captured = [...finalParts, ...interimParts].join(' ').trim();
      capturedTextRef.current = captured;
      const combined = [baseTextRef.current, captured].filter(Boolean).join(' ');
      onChange(combined.slice(0, 10000));
      if (silenceTimerRef.current !== null) window.clearTimeout(silenceTimerRef.current);
      if (combined.length >= 10000) {
        setStatus('The 10,000-character limit is reached. Finishing voice input…');
        recognitionRef.current?.stop();
      } else {
        silenceTimerRef.current = window.setTimeout(() => {
          if (!recordingRef.current || !capturedTextRef.current) return;
          setStatus('A short pause was detected. Finishing voice input…');
          recognitionRef.current?.stop();
        }, 2800);
        setStatus(interimParts.length ? 'Listening… text will continue to update as you speak.' : 'Speech captured. You can keep speaking or press Stop.');
      }
    };
    recognition.onerror = (event) => {
      failedRef.current = true;
      if (silenceTimerRef.current !== null) window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
      setError(messageForSpeechError(event.error || 'unknown'));
    };
    recognition.onend = () => {
      const wasRecording = recordingRef.current;
      if (silenceTimerRef.current !== null) window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
      setRecordingState(false);
      recognitionRef.current = null;
      if (!failedRef.current && wasRecording) {
        setStatus(capturedTextRef.current ? 'Voice input added. Review or edit the text before analyzing.' : 'Voice input stopped. You can try again or type the review.');
      }
    };

    try {
      recognition.start();
      setRecordingState(true);
      setStatus(`Listening in ${recognition.lang}. Auto-stops after about 3 seconds of silence, or press Stop.`);
    } catch {
      recognitionRef.current = null;
      setRecordingState(false);
      setError('The microphone could not start. Check browser permissions and try again.');
    }
  }

  function stopRecording() {
    if (!recordingRef.current) return;
    if (silenceTimerRef.current !== null) window.clearTimeout(silenceTimerRef.current);
    silenceTimerRef.current = null;
    setStatus('Finishing voice input…');
    recognitionRef.current?.stop();
  }

  return (
    <div className="voice-input" aria-label="Voice input controls">
      <label className="voice-input__language" htmlFor="voice-language">
        Dictation language
        <select
          id="voice-language"
          value={language}
          disabled={disabled || recording}
          onChange={(event) => setLanguage(event.target.value as 'auto' | 'en-US' | 'vi-VN')}
        >
          <option value="auto">Auto ({browserLanguage()})</option>
          <option value="en-US">English</option>
          <option value="vi-VN">Tiếng Việt</option>
        </select>
      </label>
      {!recording ? (
        <button className="btn btn-secondary voice-input__start" type="button" onClick={startRecording} disabled={disabled}>
          <span aria-hidden="true">◉</span> Voice input
        </button>
      ) : (
        <button className="btn btn-secondary voice-input__stop" type="button" onClick={stopRecording}>
          <span className="voice-input__live-dot" aria-hidden="true" /> Stop listening
        </button>
      )}
      <p className="voice-input__privacy">Audio is handled by your browser’s speech service; processing depends on that browser. The recognized text is sent to CineSentiment when you analyze it.</p>
      <p className={`voice-input__message${error ? ' is-error' : ''}`} role="status" aria-live="polite">
        {error || status || 'Microphone permission is requested only when you start voice input.'}
      </p>
    </div>
  );
}
