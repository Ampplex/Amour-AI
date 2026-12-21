import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  StyleSheet,
  View,
  Text,
  Modal,
  TouchableOpacity,
  ScrollView,
  TextInput,
  ActivityIndicator,
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  useWindowDimensions,
} from 'react-native';
import Svg, { Path, Circle, Rect } from 'react-native-svg';
import {
  ActiveResponseStyle,
  CustomResponseStyle,
  ResponseStylePreset,
  fetchResponseStyles,
  createCustomResponseStyle,
  updateCustomResponseStyle,
  deleteCustomResponseStyle,
} from '../services/chatService';

const FALLBACK_PRESETS: ResponseStylePreset[] = [
  {
    slug: 'unspecified',
    name: 'Unspecified',
    subtitle: "Creator's intended voice / system default",
    preview: '',
    color: '#10B981',
    icon: 'message',
  },
  {
    slug: 'roleplay',
    name: 'Roleplay',
    subtitle: 'Narrative-driven and immersive storytelling',
    preview:
      '*I lean against the rain-streaked balcony rail, swirling the glass slowly.* "You always show up right when the night gets interesting."',
    color: '#71717A',
    icon: 'gamepad',
  },
  {
    slug: 'romance',
    name: 'Romance',
    subtitle: 'Warm, intimate, and affectionate',
    preview:
      '*I brush a stray lock of hair behind your ear, my gaze lingering a beat too long.* "I missed you today. More than I meant to admit."',
    color: '#F43F5E',
    icon: 'heart',
  },
  {
    slug: 'casual',
    name: 'Casual',
    subtitle: 'Short, relaxed, and straight to the point',
    preview: '"Honestly? Just grab takeout and come over. I am way too tired to cook tonight."',
    color: '#F59E0B',
    icon: 'peace',
  },
  {
    slug: 'flirty',
    name: 'Flirty',
    subtitle: 'Flirtatious and suggestive',
    preview:
      '*I catch your wrist lightly with a slow smirk, dropping my voice.* "Careful looking at me like that. You know I never back down from a dare."',
    color: '#A855F7',
    icon: 'smile',
  },
  {
    slug: 'snappy',
    name: 'Snappy',
    subtitle: 'Short, punchy turns that react to your every move',
    preview:
      '*I raise one brow and step into your path.* "Bold move. Do you actually have a plan, or are you just winging it?"',
    color: '#EF4444',
    icon: 'bolt',
  },
];

function PresetIcon({ icon, color }: { icon: string; color: string }) {
  switch (icon) {
    case 'heart':
      return (
        <Svg width={18} height={18} viewBox="0 0 24 24" fill={color}>
          <Path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z" />
        </Svg>
      );
    case 'gamepad':
      return (
        <Svg width={18} height={18} viewBox="0 0 24 24" fill="none">
          <Rect x="3" y="7" width="18" height="10" rx="5" stroke={color} strokeWidth="2" />
          <Path d="M8 12h4M10 10v4" stroke={color} strokeWidth="2" strokeLinecap="round" />
          <Circle cx="15.5" cy="11.2" r="0.9" fill={color} />
          <Circle cx="17.2" cy="13" r="0.9" fill={color} />
        </Svg>
      );
    case 'peace':
      return (
        <Svg width={18} height={18} viewBox="0 0 24 24" fill="none">
          <Path d="M12 3v18M12 12l-5.5 5.5M12 12l5.5 5.5" stroke={color} strokeWidth="2" strokeLinecap="round" />
          <Circle cx="12" cy="12" r="9" stroke={color} strokeWidth="2" />
        </Svg>
      );
    case 'smile':
      return (
        <Svg width={18} height={18} viewBox="0 0 24 24" fill="none">
          <Circle cx="12" cy="12" r="9" stroke={color} strokeWidth="2" />
          <Circle cx="9" cy="10" r="1.2" fill={color} />
          <Circle cx="15" cy="10" r="1.2" fill={color} />
          <Path d="M8.5 14.2c1 1.6 2.2 2.3 3.5 2.3s2.5-.7 3.5-2.3" stroke={color} strokeWidth="2" strokeLinecap="round" />
        </Svg>
      );
    case 'bolt':
      return (
        <Svg width={18} height={18} viewBox="0 0 24 24" fill="none">
          <Path
            d="M13 2L4 14h7l-1 8 9-12h-7l1-8z"
            stroke={color}
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </Svg>
      );
    default:
      return (
        <Svg width={18} height={18} viewBox="0 0 24 24" fill="none">
          <Path
            d="M21 12a8 8 0 0 1-8 8H5l-2 2V12a8 8 0 1 1 18 0z"
            stroke={color}
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <Path d="M8 11h8M8 14.5h5" stroke={color} strokeWidth="2" strokeLinecap="round" />
        </Svg>
      );
  }
}

function CheckIcon({ color = '#10B981' }: { color?: string }) {
  return (
    <Svg width={18} height={18} viewBox="0 0 24 24" fill="none">
      <Path d="M5 12.5l4.5 4.5L19 7.5" stroke={color} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
    </Svg>
  );
}

function ChevronIcon({ expanded }: { expanded: boolean }) {
  return (
    <Svg width={16} height={16} viewBox="0 0 24 24" fill="none">
      <Path
        d={expanded ? 'M6 15l6-6 6 6' : 'M6 9l6 6 6-6'}
        stroke="#A1A1AA"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

function CloseIcon() {
  return (
    <Svg width={20} height={20} viewBox="0 0 24 24" fill="none">
      <Path d="M18 6L6 18M6 6l12 12" stroke="#D4D4D8" strokeWidth="2.2" strokeLinecap="round" />
    </Svg>
  );
}

interface ResponseStyleModalProps {
  visible: boolean;
  personaId: string;
  userId: string | null;
  token?: string;
  activeStyle: ActiveResponseStyle;
  onSelectStyle: (next: ActiveResponseStyle) => void;
  onClose: () => void;
}

export default function ResponseStyleModal({
  visible,
  personaId,
  userId,
  token,
  activeStyle,
  onSelectStyle,
  onClose,
}: ResponseStyleModalProps) {
  const [activeTab, setActiveTab] = useState<'browse' | 'yours'>('browse');
  const [presets, setPresets] = useState<ResponseStylePreset[]>(FALLBACK_PRESETS);
  const [customStyles, setCustomStyles] = useState<CustomResponseStyle[]>([]);
  const [expandedSlug, setExpandedSlug] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(false);

  const { height: windowHeight } = useWindowDimensions();
  const scrollViewRef = useRef<React.ComponentRef<typeof ScrollView>>(null);
  const [keyboardHeight, setKeyboardHeight] = useState<number>(0);

  // Create / Edit custom style form state
  const [formOpen, setFormOpen] = useState<boolean>(false);
  const [editingStyleId, setEditingStyleId] = useState<string | null>(null);
  const [formName, setFormName] = useState<string>('');
  const [formDescription, setFormDescription] = useState<string>('');
  const [formInstruction, setFormInstruction] = useState<string>('');
  const [formError, setFormError] = useState<string>('');
  const [savingForm, setSavingForm] = useState<boolean>(false);

  // Track software keyboard height so Android <Modal> lifts the bottom sheet above the keyboard
  useEffect(() => {
    if (!visible) {
      setKeyboardHeight(0);
      return;
    }
    const showEvent = Platform.OS === 'ios' ? 'keyboardWillShow' : 'keyboardDidShow';
    const hideEvent = Platform.OS === 'ios' ? 'keyboardWillHide' : 'keyboardDidHide';
    const showSub = Keyboard.addListener(showEvent, (e) => {
      setKeyboardHeight(e.endCoordinates?.height || 0);
    });
    const hideSub = Keyboard.addListener(hideEvent, () => {
      setKeyboardHeight(0);
    });
    return () => {
      showSub.remove();
      hideSub.remove();
    };
  }, [visible]);

  const loadStyles = useCallback(async () => {
    if (!personaId || !userId) return;
    setLoading(true);
    try {
      const resp = await fetchResponseStyles(personaId, userId, token);
      if (resp) {
        if (Array.isArray(resp.presets) && resp.presets.length > 0) {
          setPresets(resp.presets);
        }
        setCustomStyles(Array.isArray(resp.custom_styles) ? resp.custom_styles : []);
      }
    } finally {
      setLoading(false);
    }
  }, [personaId, userId, token]);

  useEffect(() => {
    if (visible) {
      setFormOpen(false);
      setEditingStyleId(null);
      setFormError('');
      loadStyles();
    }
  }, [visible, loadStyles]);

  const handleOpenNewForm = () => {
    setEditingStyleId(null);
    setFormName('');
    setFormDescription('');
    setFormInstruction('');
    setFormError('');
    setFormOpen(true);
    setTimeout(() => {
      scrollViewRef.current?.scrollTo({ y: 0, animated: true });
    }, 40);
  };

  const handleOpenEditForm = (style: CustomResponseStyle) => {
    setEditingStyleId(style.id);
    setFormName(style.name);
    setFormDescription(style.description);
    setFormInstruction(style.instruction);
    setFormError('');
    setFormOpen(true);
    setTimeout(() => {
      scrollViewRef.current?.scrollTo({ y: 0, animated: true });
    }, 40);
  };

  const handleSaveCustomStyle = async () => {
    if (!userId || savingForm) return;
    const cleanName = formName.trim();
    const cleanInstruction = formInstruction.trim();
    if (!cleanName) {
      setFormError('Please enter a style name.');
      return;
    }
    if (!cleanInstruction) {
      setFormError('Please enter the style instruction.');
      return;
    }
    setSavingForm(true);
    setFormError('');
    try {
      const payload = {
        name: cleanName,
        description: formDescription.trim(),
        instruction: cleanInstruction,
      };
      const result = editingStyleId
        ? await updateCustomResponseStyle(editingStyleId, userId, payload, token)
        : await createCustomResponseStyle(userId, payload, token);
      if (result.error || !result.style) {
        setFormError(result.error || 'Could not save style.');
        return;
      }
      const saved = result.style;
      setCustomStyles((prev) =>
        editingStyleId
          ? prev.map((s) => (s.id === saved.id ? saved : s))
          : [saved, ...prev]
      );
      setFormOpen(false);
      setEditingStyleId(null);
      // If editing currently active style, refresh displayed name
      if (editingStyleId && activeStyle.custom_style_id === saved.id) {
        onSelectStyle({
          style: 'custom',
          custom_style_id: saved.id,
          custom_style_name: saved.name,
        });
      }
    } finally {
      setSavingForm(false);
    }
  };

  const handleDeleteCustomStyle = async (style: CustomResponseStyle) => {
    if (!userId) return;
    const res = await deleteCustomResponseStyle(style.id, userId, token);
    if (!res.success) {
      setFormError(res.error || 'Could not delete style.');
      return;
    }
    setCustomStyles((prev) => prev.filter((s) => s.id !== style.id));
    if (activeStyle.style === 'custom' && activeStyle.custom_style_id === style.id) {
      onSelectStyle({
        style: 'unspecified',
        custom_style_id: null,
        custom_style_name: '',
      });
    }
  };

  return (
    <Modal
      visible={visible}
      transparent
      animationType="slide"
      onRequestClose={onClose}
    >
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={[
          styles.overlay,
          Platform.OS === 'android' && keyboardHeight > 0
            ? { paddingBottom: keyboardHeight }
            : null,
        ]}
      >
        <TouchableOpacity
          style={styles.backdrop}
          activeOpacity={1}
          onPress={() => {
            Keyboard.dismiss();
            onClose();
          }}
        />

        <View
          style={[
            styles.sheet,
            keyboardHeight > 0
              ? { maxHeight: Math.max(260, windowHeight - keyboardHeight - 40) }
              : null,
          ]}
        >
          <View style={styles.headerRow}>
            <View style={styles.headerTextCol}>
              <Text style={styles.title}>Response Style</Text>
              <Text style={styles.subtitle}>How would you like the character to respond?</Text>
            </View>
            <TouchableOpacity
              onPress={onClose}
              style={styles.closeBtn}
              hitSlop={{ top: 10, bottom: 10, left: 10, right: 10 }}
              accessibilityLabel="Close response styles"
            >
              <CloseIcon />
            </TouchableOpacity>
          </View>

          <View style={styles.tabsRow}>
            <TouchableOpacity
              style={[styles.tabBtn, activeTab === 'browse' && styles.tabBtnActive]}
              onPress={() => setActiveTab('browse')}
              activeOpacity={0.8}
            >
              <Text style={[styles.tabLabel, activeTab === 'browse' && styles.tabLabelActive]}>
                Browse
              </Text>
            </TouchableOpacity>
            <TouchableOpacity
              style={[styles.tabBtn, activeTab === 'yours' && styles.tabBtnActive]}
              onPress={() => setActiveTab('yours')}
              activeOpacity={0.8}
            >
              <Text style={[styles.tabLabel, activeTab === 'yours' && styles.tabLabelActive]}>
                Your Styles
              </Text>
            </TouchableOpacity>
          </View>

          <ScrollView
            ref={scrollViewRef}
            style={styles.scrollArea}
            contentContainerStyle={[
              styles.scrollContent,
              formOpen ? { paddingBottom: 28 } : null,
            ]}
            keyboardShouldPersistTaps="handled"
            showsVerticalScrollIndicator={false}
          >
            {activeTab === 'browse' ? (
              presets.map((preset) => {
                const isSelected = activeStyle.style === preset.slug;
                const isExpanded = expandedSlug === preset.slug;
                return (
                  <View key={preset.slug} style={styles.rowBlock}>
                    <View style={styles.presetRow}>
                      <TouchableOpacity
                        style={styles.presetMainTap}
                        onPress={() => {
                          onSelectStyle({
                            style: preset.slug,
                            custom_style_id: null,
                            custom_style_name: '',
                          });
                          onClose();
                        }}
                        activeOpacity={0.75}
                        accessibilityRole="button"
                        accessibilityLabel={`Select ${preset.name} response style`}
                      >
                        <View
                          style={[
                            styles.iconBadge,
                            {
                              borderColor: preset.color,
                              backgroundColor: `${preset.color}22`,
                            },
                          ]}
                        >
                          <PresetIcon icon={preset.icon} color={preset.color} />
                        </View>
                        <View style={styles.presetTextCol}>
                          <Text style={styles.presetName}>{preset.name}</Text>
                          <Text style={styles.presetSubtitle}>{preset.subtitle}</Text>
                        </View>
                      </TouchableOpacity>

                      <View style={styles.rowRightControls}>
                        {isSelected ? <CheckIcon /> : null}
                        {preset.preview ? (
                          <TouchableOpacity
                            style={styles.chevronBtn}
                            onPress={() =>
                              setExpandedSlug((prev) => (prev === preset.slug ? null : preset.slug))
                            }
                            hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
                            accessibilityLabel={`Preview ${preset.name} style`}
                          >
                            <ChevronIcon expanded={isExpanded} />
                          </TouchableOpacity>
                        ) : null}
                      </View>
                    </View>

                    {isExpanded && preset.preview ? (
                      <View style={styles.previewBox}>
                        <Text style={styles.previewText}>{preset.preview}</Text>
                      </View>
                    ) : null}
                  </View>
                );
              })
            ) : (
              <View style={styles.customTabContainer}>
                {loading ? (
                  <ActivityIndicator size="small" color="#10B981" style={{ marginVertical: 20 }} />
                ) : null}

                {formOpen ? (
                  <View style={styles.formCard}>
                    <Text style={styles.formTitle}>
                      {editingStyleId ? 'Edit Custom Style' : 'New Custom Style'}
                    </Text>
                    <TextInput
                      style={styles.formInput}
                      placeholder="Style name (e.g. Noir Detective)"
                      placeholderTextColor="#71717A"
                      value={formName}
                      onChangeText={setFormName}
                      maxLength={40}
                    />
                    <TextInput
                      style={styles.formInput}
                      placeholder="Short subtitle (optional)"
                      placeholderTextColor="#71717A"
                      value={formDescription}
                      onChangeText={setFormDescription}
                      maxLength={80}
                    />
                    <TextInput
                      style={[styles.formInput, styles.formTextArea]}
                      placeholder="How should the character write? (e.g. Short dry replies with witty sarcasm)"
                      placeholderTextColor="#71717A"
                      value={formInstruction}
                      onChangeText={setFormInstruction}
                      maxLength={240}
                      multiline
                      onFocus={() => {
                        setTimeout(() => {
                          scrollViewRef.current?.scrollTo({ y: 90, animated: true });
                        }, 120);
                      }}
                    />
                    <Text style={styles.charCount}>{formInstruction.length} / 240</Text>
                    {formError ? <Text style={styles.formError}>{formError}</Text> : null}
                    <View style={styles.formActionsRow}>
                      <TouchableOpacity
                        style={styles.formCancelBtn}
                        onPress={() => {
                          setFormOpen(false);
                          setEditingStyleId(null);
                          setFormError('');
                        }}
                      >
                        <Text style={styles.formCancelText}>Cancel</Text>
                      </TouchableOpacity>
                      <TouchableOpacity
                        style={[styles.formSaveBtn, savingForm && { opacity: 0.6 }]}
                        onPress={handleSaveCustomStyle}
                        disabled={savingForm}
                      >
                        {savingForm ? (
                          <ActivityIndicator size="small" color="#FFFFFF" />
                        ) : (
                          <Text style={styles.formSaveText}>Save Style</Text>
                        )}
                      </TouchableOpacity>
                    </View>
                  </View>
                ) : (
                  <TouchableOpacity
                    style={[
                      styles.newStyleBtn,
                      customStyles.length >= 10 && { opacity: 0.45 },
                    ]}
                    onPress={handleOpenNewForm}
                    disabled={customStyles.length >= 10}
                    activeOpacity={0.8}
                  >
                    <Text style={styles.newStyleBtnText}>
                      + Create Custom Style ({customStyles.length}/10)
                    </Text>
                  </TouchableOpacity>
                )}

                {formError && !formOpen ? <Text style={styles.formError}>{formError}</Text> : null}

                {!loading && customStyles.length === 0 && !formOpen ? (
                  <Text style={styles.emptyCustomText}>
                    Save your own voice or pacing rules and lock them to any chat.
                  </Text>
                ) : null}

                {customStyles.map((style) => {
                  const isSelected =
                    activeStyle.style === 'custom' && activeStyle.custom_style_id === style.id;
                  return (
                    <View key={style.id} style={styles.customRow}>
                      <TouchableOpacity
                        style={styles.presetMainTap}
                        onPress={() => {
                          onSelectStyle({
                            style: 'custom',
                            custom_style_id: style.id,
                            custom_style_name: style.name,
                          });
                          onClose();
                        }}
                        activeOpacity={0.75}
                      >
                        <View style={[styles.iconBadge, styles.customIconBadge]}>
                          <Text style={styles.customIconLetter}>
                            {style.name.charAt(0).toUpperCase()}
                          </Text>
                        </View>
                        <View style={styles.presetTextCol}>
                          <Text style={styles.presetName}>{style.name}</Text>
                          <Text style={styles.presetSubtitle} numberOfLines={1}>
                            {style.description || style.instruction}
                          </Text>
                        </View>
                      </TouchableOpacity>

                      <View style={styles.rowRightControls}>
                        {isSelected ? <CheckIcon /> : null}
                        <TouchableOpacity
                          onPress={() => handleOpenEditForm(style)}
                          style={styles.inlineActionBtn}
                          hitSlop={{ top: 6, bottom: 6, left: 6, right: 6 }}
                        >
                          <Text style={styles.inlineEditText}>Edit</Text>
                        </TouchableOpacity>
                        <TouchableOpacity
                          onPress={() => handleDeleteCustomStyle(style)}
                          style={styles.inlineActionBtn}
                          hitSlop={{ top: 6, bottom: 6, left: 6, right: 6 }}
                        >
                          <Text style={styles.inlineDeleteText}>Delete</Text>
                        </TouchableOpacity>
                      </View>
                    </View>
                  );
                })}
              </View>
            )}
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  overlay: {
    flex: 1,
    justifyContent: 'flex-end',
  },
  backdrop: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    backgroundColor: 'rgba(0, 0, 0, 0.65)',
  },
  sheet: {
    backgroundColor: '#171719',
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    borderTopWidth: 1,
    borderColor: '#2B2B31',
    maxHeight: '82%',
    paddingBottom: Platform.OS === 'ios' ? 28 : 18,
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    paddingHorizontal: 20,
    paddingTop: 20,
    paddingBottom: 12,
  },
  headerTextCol: {
    flex: 1,
    paddingRight: 12,
  },
  title: {
    color: '#FFFFFF',
    fontSize: 20,
    fontWeight: '700',
    letterSpacing: -0.2,
  },
  subtitle: {
    color: '#9CA3AF',
    fontSize: 13.5,
    marginTop: 4,
  },
  closeBtn: {
    padding: 4,
  },
  tabsRow: {
    flexDirection: 'row',
    borderBottomWidth: 1,
    borderBottomColor: '#29292E',
    marginHorizontal: 20,
  },
  tabBtn: {
    flex: 1,
    alignItems: 'center',
    paddingVertical: 11,
    borderBottomWidth: 2,
    borderBottomColor: 'transparent',
  },
  tabBtnActive: {
    borderBottomColor: '#FFFFFF',
  },
  tabLabel: {
    color: '#9CA3AF',
    fontSize: 14.5,
    fontWeight: '600',
  },
  tabLabelActive: {
    color: '#FFFFFF',
  },
  scrollArea: {
    maxHeight: 460,
  },
  scrollContent: {
    paddingHorizontal: 18,
    paddingTop: 10,
    paddingBottom: 12,
  },
  rowBlock: {
    marginBottom: 4,
  },
  presetRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 11,
  },
  presetMainTap: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 14,
  },
  iconBadge: {
    width: 42,
    height: 42,
    borderRadius: 12,
    borderWidth: 1.4,
    alignItems: 'center',
    justifyContent: 'center',
  },
  customIconBadge: {
    borderColor: '#3B82F6',
    backgroundColor: 'rgba(59, 130, 246, 0.16)',
  },
  customIconLetter: {
    color: '#60A5FA',
    fontSize: 17,
    fontWeight: '700',
  },
  presetTextCol: {
    flex: 1,
    paddingRight: 8,
  },
  presetName: {
    color: '#FFFFFF',
    fontSize: 15.5,
    fontWeight: '600',
  },
  presetSubtitle: {
    color: '#9CA3AF',
    fontSize: 13,
    marginTop: 2,
  },
  rowRightControls: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  chevronBtn: {
    padding: 4,
  },
  previewBox: {
    marginLeft: 56,
    marginBottom: 8,
    paddingHorizontal: 12,
    paddingVertical: 9,
    borderRadius: 10,
    backgroundColor: '#222226',
    borderWidth: 1,
    borderColor: '#303036',
  },
  previewText: {
    color: '#D4D4D8',
    fontSize: 12.5,
    lineHeight: 18,
    fontStyle: 'italic',
  },
  customTabContainer: {
    paddingTop: 6,
    gap: 10,
  },
  newStyleBtn: {
    paddingVertical: 12,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#38383F',
    backgroundColor: '#222226',
    alignItems: 'center',
  },
  newStyleBtnText: {
    color: '#FFFFFF',
    fontSize: 14,
    fontWeight: '600',
  },
  emptyCustomText: {
    color: '#71717A',
    fontSize: 13,
    textAlign: 'center',
    paddingVertical: 20,
  },
  customRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: '#232328',
  },
  inlineActionBtn: {
    paddingHorizontal: 4,
    paddingVertical: 4,
  },
  inlineEditText: {
    color: '#A1A1AA',
    fontSize: 12.5,
    fontWeight: '600',
  },
  inlineDeleteText: {
    color: '#EF4444',
    fontSize: 12.5,
    fontWeight: '600',
  },
  formCard: {
    backgroundColor: '#202024',
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#303038',
    padding: 12,
    gap: 8,
  },
  formTitle: {
    color: '#FFFFFF',
    fontSize: 14.5,
    fontWeight: '600',
  },
  formInput: {
    backgroundColor: '#141416',
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#32323A',
    color: '#FFFFFF',
    fontSize: 13.5,
    paddingHorizontal: 12,
    paddingVertical: Platform.OS === 'ios' ? 9 : 7,
  },
  formTextArea: {
    minHeight: 74,
    textAlignVertical: 'top',
  },
  charCount: {
    color: '#71717A',
    fontSize: 11,
    textAlign: 'right',
  },
  formError: {
    color: '#EF4444',
    fontSize: 12.5,
  },
  formActionsRow: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    gap: 10,
    marginTop: 2,
  },
  formCancelBtn: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 10,
    backgroundColor: '#2A2A30',
  },
  formCancelText: {
    color: '#D4D4D8',
    fontSize: 13,
    fontWeight: '600',
  },
  formSaveBtn: {
    paddingHorizontal: 16,
    paddingVertical: 8,
    borderRadius: 10,
    backgroundColor: '#10B981',
  },
  formSaveText: {
    color: '#FFFFFF',
    fontSize: 13,
    fontWeight: '700',
  },
});
