import React, { useEffect, useState } from 'react';
import {
  StyleSheet,
  View,
  Text,
  TextInput,
  TouchableOpacity,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  ActivityIndicator,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { router } from 'expo-router';
import { theme } from '../constants/theme';
import AmourLogoVector from '../components/AmourLogoVector';
import { useAuth } from '../context/AuthContext';

export default function ChooseUsernameScreen() {
  const { user, checkUsernameAvailability, updateProfile, dismissUsernameOnboarding } = useAuth();
  const [username, setUsername] = useState<string>('');
  const [status, setStatus] = useState<'idle' | 'checking' | 'available' | 'taken' | 'invalid'>('idle');
  const [hint, setHint] = useState<string>('');
  const [saving, setSaving] = useState<boolean>(false);
  const [error, setError] = useState<string>('');

  useEffect(() => {
    if (!user) {
      router.replace('/login');
    }
  }, [user]);

  useEffect(() => {
    const clean = username.trim().toLowerCase();
    if (!clean) {
      setStatus('idle');
      setHint('');
      return;
    }
    if (!/^[a-z0-9_]{3,30}$/.test(clean)) {
      setStatus('invalid');
      setHint('3–30 characters. Letters, numbers, and underscores only.');
      return;
    }

    let cancelled = false;
    setStatus('checking');
    setHint('Checking availability...');
    const timer = setTimeout(async () => {
      const res = await checkUsernameAvailability(clean, user?.id);
      if (cancelled) return;
      if (res.available) {
        setStatus('available');
        setHint(`@${res.username} is available.`);
      } else {
        setStatus('taken');
        setHint(res.error || `Username '@${clean}' is already taken.`);
      }
    }, 350);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [username, user?.id]);

  const handleSave = async () => {
    setError('');
    const clean = username.trim().toLowerCase();
    if (!/^[a-z0-9_]{3,30}$/.test(clean)) {
      setError('Username must be 3–30 characters (letters, numbers, and underscores only).');
      return;
    }

    setSaving(true);
    const check = await checkUsernameAvailability(clean, user?.id);
    if (!check.available) {
      setSaving(false);
      setStatus('taken');
      setError(check.error || `Username '@${clean}' is already taken.`);
      return;
    }

    const res = await updateProfile({ username: clean });
    setSaving(false);

    if (res.success) {
      router.replace('/(tabs)');
    } else {
      setError(res.error || 'Could not save username. Please try another.');
    }
  };

  const handleSkip = () => {
    dismissUsernameOnboarding();
    router.replace('/(tabs)');
  };

  const currentTempHandle = user?.username ? `@${user.username}` : '';

  return (
    <SafeAreaView style={styles.safeArea}>
      <KeyboardAvoidingView
        style={styles.keyboardView}
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
      >
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          showsVerticalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
        >
          <View style={styles.headerEmblem}>
            <AmourLogoVector size={120} showText={false} animated={false} />
          </View>

          <View style={styles.header}>
            <Text style={styles.title}>Pick Your Username</Text>
            <Text style={styles.subtitle}>
              This is your unique public @handle on Closi AI. Your email stays private.
            </Text>
          </View>

          {error ? (
            <View style={styles.errorContainer}>
              <Text style={styles.errorText}>{error}</Text>
            </View>
          ) : null}

          <View style={styles.form}>
            <View style={styles.inputGroup}>
              <Text style={styles.label}>Username</Text>
              <View
                style={[
                  styles.handleInputRow,
                  status === 'available' ? styles.handleInputOk : null,
                  status === 'taken' || status === 'invalid' ? styles.handleInputErr : null,
                ]}
              >
                <Text style={styles.atPrefix}>@</Text>
                <TextInput
                  style={styles.handleInput}
                  placeholder="your_handle"
                  placeholderTextColor={theme.colors.textMuted}
                  value={username}
                  onChangeText={(text) => {
                    setUsername(text.toLowerCase().replace(/[^a-z0-9_]/g, ''));
                    if (error) setError('');
                  }}
                  autoCapitalize="none"
                  autoCorrect={false}
                  maxLength={30}
                  autoFocus
                />
                {status === 'checking' ? (
                  <ActivityIndicator size="small" color={theme.colors.textMuted} />
                ) : null}
              </View>

              {hint ? (
                <Text
                  style={[
                    styles.hintText,
                    status === 'available' ? styles.hintOk : null,
                    status === 'taken' || status === 'invalid' ? styles.hintErr : null,
                  ]}
                >
                  {hint}
                </Text>
              ) : (
                <Text style={styles.hintText}>
                  3–30 characters. Letters, numbers, and underscores only.
                </Text>
              )}
            </View>

            <TouchableOpacity
              style={[
                styles.submitButton,
                saving || status === 'taken' || status === 'invalid' ? styles.submitDisabled : null,
              ]}
              onPress={handleSave}
              disabled={saving || status === 'taken' || status === 'invalid'}
              activeOpacity={0.85}
            >
              {saving ? (
                <ActivityIndicator color={theme.colors.primaryText} />
              ) : (
                <Text style={styles.submitButtonText}>Save & Continue</Text>
              )}
            </TouchableOpacity>

            <TouchableOpacity
              style={styles.skipButton}
              onPress={handleSkip}
              disabled={saving}
              activeOpacity={0.7}
            >
              <Text style={styles.skipButtonText}>
                {currentTempHandle ? `Keep ${currentTempHandle} for now` : 'Skip for now'}
              </Text>
            </TouchableOpacity>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: theme.colors.background,
  },
  keyboardView: {
    flex: 1,
  },
  scrollContent: {
    paddingHorizontal: 24,
    paddingTop: 28,
    paddingBottom: 40,
  },
  headerEmblem: {
    alignItems: 'center',
    marginBottom: 12,
  },
  header: {
    marginTop: 12,
    marginBottom: 24,
  },
  title: {
    fontFamily: 'ChangaOne-Regular',
    fontSize: 30,
    color: theme.colors.text,
    letterSpacing: 0.3,
    marginBottom: 8,
  },
  subtitle: {
    fontSize: 15,
    color: theme.colors.textSecondary,
    lineHeight: 22,
  },
  errorContainer: {
    backgroundColor: 'rgba(239, 68, 68, 0.15)',
    borderWidth: 1,
    borderColor: theme.colors.error,
    borderRadius: theme.radius.sm,
    padding: 12,
    marginBottom: 16,
  },
  errorText: {
    color: theme.colors.error,
    fontSize: 13,
    fontWeight: '500',
  },
  form: {
    gap: 18,
  },
  inputGroup: {
    gap: 8,
  },
  label: {
    fontSize: 13,
    fontWeight: '600',
    color: theme.colors.textSecondary,
    textTransform: 'uppercase',
    letterSpacing: 0.5,
  },
  handleInputRow: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: theme.colors.surface,
    borderColor: theme.colors.border,
    borderWidth: 1,
    borderRadius: theme.radius.md,
    paddingHorizontal: 16,
  },
  handleInputOk: {
    borderColor: '#10B981',
  },
  handleInputErr: {
    borderColor: theme.colors.error,
  },
  atPrefix: {
    color: theme.colors.textSecondary,
    fontSize: 17,
    fontWeight: '600',
    marginRight: 4,
  },
  handleInput: {
    flex: 1,
    paddingVertical: 14,
    color: theme.colors.text,
    fontSize: 16,
  },
  hintText: {
    fontSize: 12,
    color: theme.colors.textMuted,
  },
  hintOk: {
    color: '#10B981',
  },
  hintErr: {
    color: theme.colors.error,
  },
  submitButton: {
    backgroundColor: theme.colors.primary,
    borderRadius: theme.radius.md,
    paddingVertical: 16,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 8,
  },
  submitDisabled: {
    opacity: 0.55,
  },
  submitButtonText: {
    color: theme.colors.primaryText,
    fontFamily: 'ChangaOne-Regular',
    fontSize: 17,
    letterSpacing: 0.2,
  },
  skipButton: {
    alignItems: 'center',
    paddingVertical: 10,
  },
  skipButtonText: {
    color: theme.colors.textSecondary,
    fontSize: 14,
    fontWeight: '500',
  },
});
