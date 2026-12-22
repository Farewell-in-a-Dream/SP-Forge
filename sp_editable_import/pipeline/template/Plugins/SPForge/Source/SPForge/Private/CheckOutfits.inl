{
    struct FTestControl {
        const FSPControl* Spec=nullptr;
        UButton* Button=nullptr;
        UTextBlock* Status=nullptr;
        FIntProperty* Selection=nullptr;
        FBoolProperty* Hidden=nullptr;
        TArray<TPair<int32,int32>> Parents;
        int32 Expected=0;
    };
    TArray<FTestControl> Switches;
    TArray<TSet<int32>> ManagedSlots;
    ManagedSlots.SetNum(Config.Routes.Num());
    for(const auto& C:Config.Controls){
        if(C.Palette())continue;
        auto& Probe=Switches.AddDefaulted_GetRef();
        Probe.Spec=&C;
        Probe.Button=Cast<UButton>(UI->GetWidgetFromName(C.Button));
        Probe.Status=Cast<UTextBlock>(UI->GetWidgetFromName(C.Status));
        SP_REQUIRE(Probe.Button && Probe.Button->OnClicked.IsBound() && Probe.Status,"outfit and switch input bindings");
        if(C.Outfit()){
            Probe.Selection=FindFProperty<FIntProperty>(PanelClass,C.Hidden);
            SP_REQUIRE(Probe.Selection && C.Count()>=2 && C.Choices.Num()==C.Count() && C.ChoiceNames.Num()==C.Count(),
                       "outfit choice count, names and integer state");
        }else{
            Probe.Hidden=FindFProperty<FBoolProperty>(PanelClass,C.Hidden);
            SP_REQUIRE(Probe.Hidden,"switch keeps a boolean state");
        }
        for(int32 BIdx:C.Members){
            const auto& B=Config.Bindings[BIdx];
            for(int32 Slot:B.Slots)ManagedSlots[B.Route].Add(Slot);
        }
    }
    // Each choice describes its entire subtree. Derive gates from the plan,
    // independently of the Blueprint that handles and applies input.
    for(auto& Probe:Switches){
        for(int32 I=0;I<Switches.Num();++I){
            const auto& Parent=*Switches[I].Spec;
            if(&Parent==Probe.Spec || Parent.Route!=Probe.Spec->Route || !Parent.Outfit())continue;
            if(Probe.Selection && Parent.Slots.Num()==Probe.Spec->Slots.Num() && (&Switches[I] > &Probe))continue;
            for(int32 Option=0;Option<Parent.Choices.Num();++Option){
                if(!Probe.Spec->Slots.ContainsByPredicate([&](int32 Slot){return !Parent.Choices[Option].Contains(Slot);})){
                    Probe.Parents.Emplace(I,Option);
                }
            }
        }
    }
    for(auto& Probe:Switches){
        Probe.Parents.Sort([&](const auto& A,const auto& B){return Switches[A.Key].Parents.Num()<Switches[B.Key].Parents.Num();});
    }
    const auto Child=Switches.IndexOfByPredicate([](const FTestControl& P){return P.Hidden && !P.Parents.IsEmpty();});
    const int32 RememberedChild=Child!=INDEX_NONE?Child:Switches.IndexOfByPredicate([](const FTestControl& P){return !P.Parents.IsEmpty();});
    auto ReadSaved=[&](USaveGame* Save,const FTestControl& Probe){
        if(Probe.Selection){
            auto* Field=FindFProperty<FIntProperty>(Save->GetClass(),Probe.Spec->SaveField);
            return Field?Field->GetPropertyValue_InContainer(Save):INDEX_NONE;
        }
        auto* Field=FindFProperty<FBoolProperty>(Save->GetClass(),Probe.Spec->SaveField);
        return Field?static_cast<int32>(Field->GetPropertyValue_InContainer(Save)):INDEX_NONE;
    };
    auto SavedChoice=[](const FTestControl& Probe){
        return Probe.Selection && Probe.Spec->Choices.Last().IsEmpty()?Probe.Spec->Count()-1:1;
    };
    const FString SaveSlot=Config.SaveSlot();
    auto* Existing=UGameplayStatics::DoesSaveGameExist(SaveSlot,0)?UGameplayStatics::LoadGameFromSlot(SaveSlot,0):nullptr;
    SP_REQUIRE(!Cold || Existing,"outfit cold process loaded the prior save");
    for(auto& Probe:Switches){
        Probe.Expected=Existing?ReadSaved(Existing,Probe):0;
        const int32 Count=Probe.Selection?Probe.Spec->Count():2;
        SP_REQUIRE(Probe.Expected>=0 && Probe.Expected<Count,"outfit or switch saved value is present and in range");
        if(Cold && Probe.Selection && Probe.Parents.IsEmpty()){
            SP_REQUIRE(Probe.Expected==SavedChoice(Probe),"cold save contains the non-default top-level outfit");
        }
    }
    if(Cold && RememberedChild!=INDEX_NONE){
        SP_REQUIRE(Switches[RememberedChild].Expected==SavedChoice(Switches[RememberedChild]),"cold save retains the edited child state");
    }

    struct FTestPeer {
        int32 Route;
        USkeletalMeshComponent* Component;
    };
    TArray<FTestPeer> Peers{{Config.Local,Target},{Config.Local,Still}};
    for(int32 Route=0;Route<Config.Routes.Num();++Route){
        if(Route==Config.Local || ManagedSlots[Route].IsEmpty())continue;
        for(const FString& Package:Config.Routes[Route].Peers){
            // Worker checks each mesh immediately after importing it. Families
            // later in the build may have controls but no mesh package yet.
            if(!FPackageName::DoesPackageExist(Package))continue;
            const FString AssetPath=Package+TEXT(".")+FPackageName::GetShortName(Package);
            auto* Asset=LoadObject<USkeletalMesh>(nullptr,*AssetPath);
            SP_REQUIRE(Asset && Asset!=Mesh,"mounted another outfit route's actual mesh");
            auto* Preview=SpawnPreview(W->SpawnActor<APawn>(),Asset,true);
            Peers.Add(FTestPeer{Route,Preview});
            break;
        }
    }
    auto WantsShown=[&](int32 Route,int32 Slot){
        for(const auto& Probe:Switches){
            const auto& C=*Probe.Spec;
            for(int32 BIdx:C.Members){
                const auto& B=Config.Bindings[BIdx];
                if(B.Route!=Route || !B.Slots.Contains(Slot))continue;
                if(B.Outfit()?!B.Choices[Probe.Expected].Contains(Slot):Probe.Expected!=0)return false;
            }
        }
        return true;
    };
    auto MatchesMasks=[&](const FTestPeer& Peer,bool Report=false){
        for(int32 LOD=0;LOD<Peer.Component->GetNumLODs();++LOD){
            for(int32 Slot:ManagedSlots[Peer.Route]){
                const bool Expected=WantsShown(Peer.Route,Slot);
                if(Peer.Component->IsMaterialSectionShown(Slot,LOD)==Expected)continue;
                if(Report)UE_LOG(LogTemp,Error,TEXT("SP_VERIFY outfit route %d slot %d LOD %d expected shown %d"),
                    Peer.Route,Slot,LOD,Expected);
                return false;
            }
        }
        return true;
    };
    auto Matches=[&](){
        for(const auto& Probe:Switches){
            const int32 Actual=Probe.Selection?Probe.Selection->GetPropertyValue_InContainer(UI):
                static_cast<int32>(Probe.Hidden->GetPropertyValue_InContainer(UI));
            if(Actual!=Probe.Expected){
                UE_LOG(LogTemp,Error,TEXT("SP_VERIFY outfit state %s expected %d got %d"),*Probe.Spec->Title,Probe.Expected,Actual);
                return false;
            }
            const bool Enabled=!Probe.Parents.ContainsByPredicate([&](const auto& Parent){return Switches[Parent.Key].Expected!=Parent.Value;});
            if(Probe.Button->GetIsEnabled()!=Enabled)return false;
            if(Probe.Selection && Border->IsVisible() &&
               Probe.Status->GetText().ToString()!=FString::Printf(TEXT("%d/%d"),Actual+1,Probe.Spec->Count())){
                UE_LOG(LogTemp,Error,TEXT("SP_VERIFY outfit badge %s is %s"),*Probe.Spec->Title,*Probe.Status->GetText().ToString());
                return false;
            }
        }
        for(const auto& Peer:Peers)if(!MatchesMasks(Peer,true))return false;
        return !Still->IsMaterialSectionShown(0,0);
    };
    Still->ShowMaterialSection(0,0,false,0);
    TickPanel();
    SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor && !PC->IsInputKeyDown(PanelKey),"outfit restore stays collapsed before any key");
    SP_REQUIRE(DiskError && !DiskError->GetPropertyValue_InContainer(UI),"outfit settings initialized without errors");
    SP_REQUIRE(Matches(),"initial outfit selection, child values and all present mesh LODs before F8");
    auto* Offset=FindFProperty<FStructProperty>(PanelClass,TEXT("SPOffset"));
    SP_REQUIRE(Offset && Offset->Struct==TBaseStructure<FVector2D>::Get(),"outfit panel position field");
    const FVector2D SavedPosition(-35.,28.);
    if(Cold){
        SP_REQUIRE(Offset->ContainerPtrToValuePtr<FVector2D>(UI)->Equals(SavedPosition,0.01),"cold outfit panel position restored");
        if(Peers.Num()>2){
            auto MatchesSavedPalette=[&](const FTestPeer& Peer){
                for(const auto& Binding:Config.Bindings){
                    if(Binding.Route!=Peer.Route || !Binding.Palette())continue;
                    const auto* Saved=FindFProperty<FIntProperty>(Existing->GetClass(),Binding.SaveField);
                    if(!Saved)return false;
                    const int32 Choice=Saved->GetPropertyValue_InContainer(Existing);
                    if(!Binding.Images.IsValidIndex(Choice))return false;
                    if(Choice==0)continue;
                    for(int32 Slot:Binding.Slots){
                        auto* Material=Cast<UMaterialInstanceDynamic>(Peer.Component->GetMaterial(Slot));
                        if(!Material)return false;
                        for(const auto& Parameter:Binding.Parameters){
                            const auto* Texture=Material->K2_GetTextureParameterValue(*Parameter);
                            if(!Texture || Texture->GetOutermost()->GetName()!=Binding.Images[Choice])return false;
                        }
                        for(const auto& Pair:Config.Routes[Peer.Route].Mirrors){
                            if(Pair.Value==Slot && Peer.Component->GetMaterial(Pair.Key)!=Material)return false;
                        }
                    }
                }
                return true;
            };
            // A palette-only mesh has no controlled visibility section to invert.
            // Verify that a saved alternate texture is actually missing at spawn.
            auto StartsStale=[&](const FTestPeer& Peer){
                if(!ManagedSlots[Peer.Route].IsEmpty())return !MatchesMasks(Peer);
                bool NeedsPalette=false;
                for(const auto& Binding:Config.Bindings){
                    if(Binding.Route!=Peer.Route || !Binding.Palette())continue;
                    const auto* Saved=FindFProperty<FIntProperty>(Existing->GetClass(),Binding.SaveField);
                    if(!Saved)return false;
                    const int32 Choice=Saved->GetPropertyValue_InContainer(Existing);
                    if(!Binding.Images.IsValidIndex(Choice))return false;
                    NeedsPalette|=Choice!=0;
                }
                return !NeedsPalette || !MatchesSavedPalette(Peer);
            };
            auto ResetMasks=[&](const FTestPeer& Peer){
                for(int32 LOD=0;LOD<Peer.Component->GetNumLODs();++LOD){
                    for(int32 Slot:ManagedSlots[Peer.Route]){
                        Peer.Component->ShowMaterialSection(Slot,Slot,!WantsShown(Peer.Route,Slot),LOD);
                    }
                }
            };
            auto WaitForPreview=[&](const FTestPeer& Peer){
                for(int32 Frame=0;Frame<22;++Frame){
                    W->RealTimeSeconds+=1.0/60.0;
                    TickPanel();
                    if(!UI->IsInViewport() || Border->IsVisible() || PC->bShowMouseCursor ||
                       PC->IsInputKeyDown(PanelKey) || Overlay->GetChildren()->Num()!=1)return false;
                    if(MatchesMasks(Peer) && MatchesSavedPalette(Peer))return true;
                }
                return false;
            };
            auto AddRoot=[](AActor* Actor){
                auto* Root=NewObject<USceneComponent>(Actor);
                Actor->SetRootComponent(Root);
                Root->RegisterComponent();
                return Root;
            };
            auto* PreviewPawn=W->SpawnActor<APawn>();
            auto* AttachmentOwner=W->SpawnActor<AActor>();
            auto* AttachedOwner=W->SpawnActor<AActor>();
            auto* DetachedOwner=W->SpawnActor<AActor>();
            const auto& Other=Peers[2];
            const FTestPeer Attached{Other.Route,SpawnPreview(AttachedOwner,Other.Component->GetSkeletalMeshAsset(),true)};
            const FTestPeer Detached{Config.Local,SpawnPreview(DetachedOwner,Mesh,true)};
            const int32 Result=[&](){
                auto* PawnRoot=AddRoot(PreviewPawn);
                auto* AttachmentRoot=AddRoot(AttachmentOwner);
                SP_REQUIRE(AttachmentRoot->AttachToComponent(PawnRoot,FAttachmentTransformRules::KeepRelativeTransform) &&
                    Attached.Component->AttachToComponent(AttachmentRoot,FAttachmentTransformRules::KeepRelativeTransform),
                    "late outfit preview uses a two-level attachment under a non-anchor pawn");
                ResetMasks(Attached);
                ResetMasks(Detached);
                Attached.Component->SetLastRenderTime(-100.f);
                Detached.Component->SetLastRenderTime(-100.f);
                SP_REQUIRE(Target->WasRecentlyRendered(0.35f) && !Attached.Component->WasRecentlyRendered(0.35f) &&
                    !Detached.Component->WasRecentlyRendered(0.35f) && StartsStale(Attached) && StartsStale(Detached),
                    "new non-ticking outfit previews start inactive with unrestored sections or alternate palettes");
                SP_REQUIRE(WaitForPreview(Attached),"non-anchor attached preview restores saved outfit and palette before F8");
                // The synthetic panel frames do not advance the world clock on their own.
                W->RealTimeSeconds+=2.0;
                SP_REQUIRE(WaitForPreview(Detached),"ordinary detached preview restores saved outfit and palette before F8");
                const int32 Slot=*ManagedSlots[Attached.Route].begin();
                const int32 LastLOD=Attached.Component->GetNumLODs()-1;
                Attached.Component->ShowMaterialSection(Slot,Slot,!WantsShown(Attached.Route,Slot),LastLOD);
                SP_REQUIRE(!MatchesMasks(Attached) && WaitForPreview(Attached),
                    "closed outfit preview repairs one reset LOD on a known attachment");
                SP_REQUIRE(TargetProp->GetObjectPropertyValue_InContainer(UI)==Target && Matches(),
                    "silent preview sync preserves the active outfit target and controls");
                for(const auto& Peer:Peers)Peer.Component->SetVisibility(false);
                Attached.Component->SetVisibility(false);Detached.Component->SetVisibility(false);
                TickPanel();
                SP_REQUIRE(!TargetProp->GetObjectPropertyValue_InContainer(UI) && !Border->IsVisible() && !PC->bShowMouseCursor,
                    "combined team teardown releases input and target");
                for(int Frame=0;Frame<6;++Frame)TickPanel();
                Attached.Component->SetVisibility(true);Detached.Component->SetVisibility(true);
                ResetMasks(Attached);ResetMasks(Detached);
                for(const auto& Peer:{Attached,Detached}){
                    Peer.Component->EmptyOverrideMaterials();
                    Peer.Component->SetLastRenderTime(-100.f);
                }
                SP_REQUIRE(WaitForPreview(Attached) && WaitForPreview(Detached) && !TargetProp->GetObjectPropertyValue_InContainer(UI),
                    "re-entered team restores both inactive routes and materials without F8 or recent renders");
                for(const auto& Peer:Peers){Peer.Component->SetVisibility(true);Peer.Component->SetLastRenderTime(W->GetTimeSeconds());}
                for(int Frame=0;Frame<32 && !TargetProp->GetObjectPropertyValue_InContainer(UI);++Frame)TickPanel();
                SP_REQUIRE(TargetProp->GetObjectPropertyValue_InContainer(UI) && !Border->IsVisible() && !PC->bShowMouseCursor && Matches(),
                    "re-entry accepts an input owner only once it is live again");
                return 0;
            }();
            for(const auto& Peer:{Attached,Detached})Peer.Component->UnregisterComponent();
            DetachedOwner->Destroy();
            AttachedOwner->Destroy();
            AttachmentOwner->Destroy();
            PreviewPawn->Destroy();
            if(Result)return Result;
        }
    }
    Step(false,true);Step(false,false);
    SP_REQUIRE(Border->IsVisible() && PC->bShowMouseCursor && Matches(),"outfit panel opens with exact choice badges");
    if(Cold){
        SP_REQUIRE(FVector2D(Border->GetRenderTransform().Translation).Equals(SavedPosition,0.01),"cold outfit panel opens at saved position");
    }else{
        auto Active=[&](int32 I){
            return !Switches[I].Parents.ContainsByPredicate([&](const auto& Parent){return Switches[Parent.Key].Expected!=Parent.Value;});
        };
        auto Trigger=[&](int32 I,bool Hotkey){
            auto& Probe=Switches[I];
            if(Active(I)){
                const int32 Count=Probe.Selection?Probe.Spec->Count():2;
                Probe.Expected=(Probe.Expected+1)%Count;
            }
            if(Hotkey)KeyInput(Probe.Spec->Key,true);else Probe.Button->OnClicked.Broadcast();
            TickPanel();
            const bool PanelMatches=Matches();
            // Force a native reset and check the animation-side rule independently.
            for(int32 Slot:ManagedSlots[Config.Local])Target->ShowMaterialSection(Slot,Slot,!WantsShown(Config.Local,Slot),0);
            Update();
            const bool SameFrame=PanelMatches && Matches();
            if(!Hotkey)return SameFrame;
            TickPanel();
            const bool Held=Matches();
            KeyInput(Probe.Spec->Key,false);
            TickPanel();
            return SameFrame && Held && Matches();
        };
        auto Select=[&](int32 I,int32 Wanted){
            if(!Active(I))return false;
            while(Switches[I].Expected!=Wanted)if(!Trigger(I,false))return false;
            return true;
        };
        auto Enter=[&](int32 I){
            for(const auto& Parent:Switches[I].Parents)if(!Select(Parent.Key,Parent.Value))return false;
            return true;
        };
        for(int32 I=0;I<Switches.Num();++I){
            const auto& Probe=Switches[I];
            SP_REQUIRE(Enter(I),"selected prerequisite outfit choices");
            if(Probe.Selection){
                const int32 Start=Probe.Expected;
                SP_REQUIRE(Trigger(I,true),"outfit hotkey switches every LOD in one frame and holds one choice");
                for(int32 K=1;K<Probe.Spec->Count();++K){
                    SP_REQUIRE(Trigger(I,false),"outfit button cycles one mutually exclusive choice per frame");
                    if(Probe.Spec->Choices[Probe.Expected].IsEmpty()){
                        SP_REQUIRE(Matches(),"all-off choice leaves no managed part visible and keeps unrelated slots unchanged");
                    }
                }
                SP_REQUIRE(Probe.Expected==Start,"outfit wraps after all choices");
            }else{
                SP_REQUIRE(Trigger(I,true),"ordinary switch still changes every LOD in an outfit panel");
            }
            if(!Probe.Parents.IsEmpty()){
                if(Probe.Selection){
                    SP_REQUIRE(Trigger(I,false),"nested selector changes its own remembered choice");
                }
                const int32 Remembered=Probe.Expected;
                for(const auto& Gate:Probe.Parents){
                    const int32 Other=(Gate.Value+1)%Switches[Gate.Key].Spec->Count();
                    SP_REQUIRE(Select(Gate.Key,Other) && !Active(I),"switching away deactivates descendants");
                    // Broadcast directly so the Blueprint must reject stale
                    // button events as well as regular keyboard input.
                    SP_REQUIRE(Trigger(I,false) && Probe.Expected==Remembered,"inactive child's button is ignored");
                    SP_REQUIRE(Trigger(I,true) && Probe.Expected==Remembered,"inactive child's hotkey is ignored");
                    SP_REQUIRE(Select(Gate.Key,Gate.Value) && Active(I) && Probe.Expected==Remembered && Matches(),
                               "returning to a choice preserves the nested selector or switch state");
                }
            }
        }
        if(RememberedChild!=INDEX_NONE){
            SP_REQUIRE(Enter(RememberedChild) && Select(RememberedChild,SavedChoice(Switches[RememberedChild])),"set non-default child state for restart");
        }
        for(int32 I=0;I<Switches.Num();++I){
            if(Switches[I].Selection && Switches[I].Parents.IsEmpty()){
                SP_REQUIRE(Select(I,SavedChoice(Switches[I])),"set non-default outfit choice for restart");
            }
        }
    }
    Close->OnClicked.Broadcast();TickPanel();
    SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"closing outfit panel returns the cursor");
    for(int32 Slot:ManagedSlots[Config.Local]){
        const int32 LastLOD=Still->GetNumLODs()-1;
        Still->ShowMaterialSection(Slot,Slot,!WantsShown(Config.Local,Slot),LastLOD);
    }
    for(int32 I=0;I<47;++I)TickPanel();
    SP_REQUIRE(Matches(),"closed outfit panel corrects an isolated LOD reset and preserves native masks");
    if(Cold){
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY COLD DONE"));
    }else{
        *Offset->ContainerPtrToValuePtr<FVector2D>(UI)=SavedPosition;
        TickPanel();
        auto* Saved=UGameplayStatics::LoadGameFromSlot(SaveSlot,0);
        SP_REQUIRE(Saved && !DiskError->GetPropertyValue_InContainer(UI),"outfit interactions wrote the real save file");
        for(const auto& Probe:Switches){
            SP_REQUIRE(ReadSaved(Saved,Probe)==Probe.Expected,"outfit choice and child state persisted independently");
        }
        auto* Position=FindFProperty<FStructProperty>(Saved->GetClass(),TEXT("SavedOffset"));
        SP_REQUIRE(Position && Position->Struct==TBaseStructure<FVector2D>::Get() &&
                   Position->ContainerPtrToValuePtr<FVector2D>(Saved)->Equals(SavedPosition,0.01),"outfit position persisted");
    }
    if(Peers.Num()>2)UE_LOG(LogTemp,Display,TEXT("SP_VERIFY ROUTES DONE"));
    for(int32 I=2;I<Peers.Num();++I){
        auto* Component=Peers[I].Component;
        auto* PreviewOwner=Component->GetOwner();
        Component->UnregisterComponent();
        PreviewOwner->Destroy();
    }
    UE_LOG(LogTemp,Display,TEXT("SP_VERIFY OUTFITS DONE"));
}
